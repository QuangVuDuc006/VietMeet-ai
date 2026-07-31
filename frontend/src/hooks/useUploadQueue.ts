import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, uploadMeeting } from "../api/client";

export type UploadQueueStatus =
  | "waiting"
  | "uploading"
  | "queued"
  | "failed"
  | "cancelled";

export interface UploadQueueInput {
  file: File;
  title?: string;
}

export interface UploadQueueItem {
  id: string;
  fileName: string;
  fileSize: number;
  status: UploadQueueStatus;
  progress: number;
  error: string | null;
  meetingId: string | null;
  jobId: string | null;
}

interface InternalQueueEntry extends UploadQueueInput {
  id: string;
}

export interface UseUploadQueueOptions {
  concurrency?: number;
  onQueued?: (item: UploadQueueItem) => void;
}

let nextQueueItemId = 0;

function createQueueId(): string {
  nextQueueItemId += 1;
  return `upload-${Date.now()}-${nextQueueItemId}`;
}

function readableUploadError(error: unknown): string {
  if (error instanceof ApiError && error.message.trim()) {
    return error.message;
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return "Không thể tải tệp âm thanh. Vui lòng thử lại.";
}

export function useUploadQueue({
  concurrency = 2,
  onQueued,
}: UseUploadQueueOptions = {}) {
  const [items, setItems] = useState<UploadQueueItem[]>([]);
  const pendingRef = useRef<InternalQueueEntry[]>([]);
  const entriesRef = useRef(new Map<string, InternalQueueEntry>());
  const controllersRef = useRef(new Map<string, AbortController>());
  const activeCountRef = useRef(0);
  const mountedRef = useRef(true);
  const onQueuedRef = useRef(onQueued);
  const pumpRef = useRef<() => void>(() => undefined);

  onQueuedRef.current = onQueued;

  const updateItem = useCallback(
    (id: string, update: Partial<UploadQueueItem>) => {
      if (!mountedRef.current) return;
      setItems((current) =>
        current.map((item) => (item.id === id ? { ...item, ...update } : item)),
      );
    },
    [],
  );

  pumpRef.current = () => {
    while (
      mountedRef.current &&
      activeCountRef.current < Math.max(1, concurrency) &&
      pendingRef.current.length > 0
    ) {
      const entry = pendingRef.current.shift();
      if (!entry) return;

      const controller = new AbortController();
      controllersRef.current.set(entry.id, controller);
      activeCountRef.current += 1;
      updateItem(entry.id, {
        status: "uploading",
        progress: 0,
        error: null,
      });

      void uploadMeeting({
        file: entry.file,
        title: entry.title,
        signal: controller.signal,
        onProgress: (progress) => updateItem(entry.id, { progress }),
      })
        .then((created) => {
          const queuedItem: UploadQueueItem = {
            id: entry.id,
            fileName: entry.file.name,
            fileSize: entry.file.size,
            status: "queued",
            progress: 100,
            error: null,
            meetingId: created.meeting_id,
            jobId: created.job_id,
          };
          updateItem(entry.id, queuedItem);
          onQueuedRef.current?.(queuedItem);
        })
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === "AbortError") {
            updateItem(entry.id, {
              status: "cancelled",
              error: null,
            });
            return;
          }
          updateItem(entry.id, {
            status: "failed",
            error: readableUploadError(error),
          });
        })
        .finally(() => {
          controllersRef.current.delete(entry.id);
          activeCountRef.current = Math.max(0, activeCountRef.current - 1);
          pumpRef.current();
        });
    }
  };

  const enqueue = useCallback((inputs: UploadQueueInput[]) => {
    if (inputs.length === 0) return;
    const entries = inputs.map<InternalQueueEntry>((input) => ({
      ...input,
      id: createQueueId(),
    }));
    entries.forEach((entry) => entriesRef.current.set(entry.id, entry));
    pendingRef.current.push(...entries);
    setItems((current) => [
      ...current,
      ...entries.map((entry) => ({
        id: entry.id,
        fileName: entry.file.name,
        fileSize: entry.file.size,
        status: "waiting" as const,
        progress: 0,
        error: null,
        meetingId: null,
        jobId: null,
      })),
    ]);
    window.queueMicrotask(() => pumpRef.current());
  }, []);

  const cancel = useCallback((id: string) => {
    const pendingIndex = pendingRef.current.findIndex((entry) => entry.id === id);
    if (pendingIndex >= 0) {
      pendingRef.current.splice(pendingIndex, 1);
      updateItem(id, { status: "cancelled", error: null });
      return;
    }
    controllersRef.current.get(id)?.abort();
  }, [updateItem]);

  const retry = useCallback((id: string) => {
    const entry = entriesRef.current.get(id);
    if (!entry || controllersRef.current.has(id)) return;
    pendingRef.current.push(entry);
    updateItem(id, {
      status: "waiting",
      progress: 0,
      error: null,
      meetingId: null,
      jobId: null,
    });
    window.queueMicrotask(() => pumpRef.current());
  }, [updateItem]);

  const remove = useCallback((id: string) => {
    if (controllersRef.current.has(id)) return;
    pendingRef.current = pendingRef.current.filter((entry) => entry.id !== id);
    entriesRef.current.delete(id);
    setItems((current) => current.filter((item) => item.id !== id));
  }, []);

  useEffect(() => () => {
    mountedRef.current = false;
    controllersRef.current.forEach((controller) => controller.abort());
    controllersRef.current.clear();
    pendingRef.current = [];
  }, []);

  return {
    items,
    enqueue,
    cancel,
    retry,
    remove,
    hasActiveUploads: items.some(
      (item) => item.status === "waiting" || item.status === "uploading",
    ),
  };
}
