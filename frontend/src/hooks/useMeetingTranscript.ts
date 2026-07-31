import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getTranscript } from "../api/client";
import type { TranscriptResponse, TranscriptSegment } from "../types/api";

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

function readableError(error: unknown): string {
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "Không thể tải bản ghi của cuộc họp.";
}

export function useMeetingTranscript(meetingId: string) {
  const [transcript, setTranscript] = useState<TranscriptResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isNotFound, setIsNotFound] = useState(false);
  const requestControllerRef = useRef<AbortController | null>(null);

  const refetch = useCallback(async (): Promise<void> => {
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;
    setIsLoading(true);
    setError(null);
    setIsNotFound(false);

    try {
      const nextTranscript = await getTranscript(meetingId, controller.signal);
      if (requestControllerRef.current !== controller) {
        return;
      }
      if (nextTranscript.meeting_id !== meetingId) {
        throw new ApiError(
          "Máy chủ trả về bản ghi không thuộc cuộc họp hiện tại.",
        );
      }
      setTranscript(nextTranscript);
    } catch (requestError) {
      if (
        requestControllerRef.current !== controller ||
        isAbortError(requestError)
      ) {
        return;
      }
      setError(readableError(requestError));
      setIsNotFound(
        requestError instanceof ApiError &&
          (requestError.status === 404 ||
            requestError.code === "meeting_not_found"),
      );
    } finally {
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
        setIsLoading(false);
      }
    }
  }, [meetingId]);

  useEffect(() => {
    setTranscript(null);
    void refetch();
    return () => {
      requestControllerRef.current?.abort();
      requestControllerRef.current = null;
    };
  }, [refetch]);

  const applySegmentUpdate = useCallback(
    (updatedSegment: TranscriptSegment): void => {
      setTranscript((currentTranscript) => {
        if (
          currentTranscript === null ||
          currentTranscript.meeting_id !== meetingId ||
          !currentTranscript.segments.some(
            (segment) => segment.id === updatedSegment.id,
          )
        ) {
          return currentTranscript;
        }
        return {
          ...currentTranscript,
          segments: currentTranscript.segments.map((segment) =>
            segment.id === updatedSegment.id ? updatedSegment : segment,
          ),
        };
      });
    },
    [meetingId],
  );

  return {
    transcript,
    isLoading,
    error,
    isNotFound,
    refetch,
    applySegmentUpdate,
  };
}
