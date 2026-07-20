import { useCallback, useEffect, useReducer, useRef } from "react";

import {
  ApiError,
  getJobStatus,
  getTranscript,
  uploadMeeting,
} from "../api/client";
import type {
  JobStatusResponse,
  TranscriptResponse,
} from "../types/api";

export type TranscriptionPhase =
  | "idle"
  | "uploading"
  | "processing"
  | "loading-transcript"
  | "completed"
  | "no-speech"
  | "failed";

type RetryKind = "upload" | "poll" | "transcript" | null;

export interface TranscriptionState {
  phase: TranscriptionPhase;
  uploadProgress: number;
  job: JobStatusResponse | null;
  transcript: TranscriptResponse | null;
  errorMessage: string | null;
  connectionMessage: string | null;
  retryKind: RetryKind;
}

const initialState: TranscriptionState = {
  phase: "idle",
  uploadProgress: 0,
  job: null,
  transcript: null,
  errorMessage: null,
  connectionMessage: null,
  retryKind: null,
};

type Action =
  | { type: "UPLOAD_STARTED" }
  | { type: "UPLOAD_PROGRESS"; progress: number }
  | { type: "JOB_CREATED"; job: JobStatusResponse }
  | { type: "JOB_UPDATED"; job: JobStatusResponse }
  | { type: "POLL_INTERRUPTED"; message: string }
  | { type: "TRANSCRIPT_LOADING"; job: JobStatusResponse }
  | { type: "TRANSCRIPT_LOADED"; transcript: TranscriptResponse }
  | { type: "FAILED"; message: string; retryKind: Exclude<RetryKind, null> }
  | { type: "RESET" };

function reducer(
  state: TranscriptionState,
  action: Action,
): TranscriptionState {
  switch (action.type) {
    case "UPLOAD_STARTED":
      return {
        ...initialState,
        phase: "uploading",
      };
    case "UPLOAD_PROGRESS":
      return {
        ...state,
        uploadProgress: action.progress,
      };
    case "JOB_CREATED":
    case "JOB_UPDATED":
      return {
        ...state,
        phase: "processing",
        uploadProgress: 100,
        job: action.job,
        errorMessage: null,
        connectionMessage: null,
        retryKind: null,
      };
    case "POLL_INTERRUPTED":
      return {
        ...state,
        connectionMessage: action.message,
      };
    case "TRANSCRIPT_LOADING":
      return {
        ...state,
        phase: "loading-transcript",
        job: action.job,
        connectionMessage: null,
      };
    case "TRANSCRIPT_LOADED":
      return {
        ...state,
        phase:
          action.transcript.segments.length === 0 ? "no-speech" : "completed",
        transcript: action.transcript,
        errorMessage: null,
        connectionMessage: null,
        retryKind: null,
      };
    case "FAILED":
      return {
        ...state,
        phase: "failed",
        errorMessage: action.message,
        connectionMessage: null,
        retryKind: action.retryKind,
      };
    case "RESET":
      return initialState;
  }
}

function readableError(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.message.trim() !== "") {
    return error.message;
  }
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return fallback;
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

function isRetryablePollError(error: unknown): boolean {
  return (
    !(error instanceof ApiError) ||
    error.status === null ||
    error.status === 408 ||
    error.status === 429 ||
    (error.status >= 500 && error.status <= 599)
  );
}

export interface UseTranscriptionJobOptions {
  pollIntervalMs?: number;
  maxConsecutivePollErrors?: number;
}

export interface StartTranscriptionInput {
  file: File;
  title?: string;
}

export function useTranscriptionJob({
  pollIntervalMs = 1_000,
  maxConsecutivePollErrors = 3,
}: UseTranscriptionJobOptions = {}) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const generationRef = useRef(0);
  const timerRef = useRef<number | null>(null);
  const uploadControllerRef = useRef<AbortController | null>(null);
  const requestControllerRef = useRef<AbortController | null>(null);
  const lastInputRef = useRef<StartTranscriptionInput | null>(null);
  const lastIdsRef = useRef<{ jobId: string; meetingId: string } | null>(null);

  const stopActiveOperations = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    uploadControllerRef.current?.abort();
    uploadControllerRef.current = null;
    requestControllerRef.current?.abort();
    requestControllerRef.current = null;
  }, []);

  const beginGeneration = useCallback(() => {
    generationRef.current += 1;
    stopActiveOperations();
    return generationRef.current;
  }, [stopActiveOperations]);

  const loadTranscript = useCallback(
    async (
      meetingId: string,
      generation: number,
      terminalJob: JobStatusResponse,
    ) => {
      if (generationRef.current !== generation) {
        return;
      }
      dispatch({ type: "TRANSCRIPT_LOADING", job: terminalJob });
      const controller = new AbortController();
      requestControllerRef.current = controller;

      try {
        const transcript = await getTranscript(meetingId, controller.signal);
        if (generationRef.current !== generation) {
          return;
        }
        if (transcript.meeting_id !== meetingId) {
          throw new ApiError(
            "Máy chủ trả về bản ghi không thuộc cuộc họp hiện tại.",
          );
        }
        dispatch({ type: "TRANSCRIPT_LOADED", transcript });
      } catch (error) {
        if (
          generationRef.current !== generation ||
          isAbortError(error)
        ) {
          return;
        }
        dispatch({
          type: "FAILED",
          message: readableError(error, "Không thể tải bản ghi cuộc họp."),
          retryKind: "transcript",
        });
      } finally {
        if (requestControllerRef.current === controller) {
          requestControllerRef.current = null;
        }
      }
    },
    [],
  );

  const pollJob = useCallback(
    async function pollOnce(
      jobId: string,
      meetingId: string,
      generation: number,
      consecutiveErrors = 0,
    ): Promise<void> {
      if (generationRef.current !== generation) {
        return;
      }

      const controller = new AbortController();
      requestControllerRef.current = controller;
      try {
        const job = await getJobStatus(jobId, controller.signal);
        if (generationRef.current !== generation) {
          return;
        }
        if (job.job_id !== jobId || job.meeting_id !== meetingId) {
          throw new ApiError(
            "Máy chủ trả về trạng thái không thuộc công việc hiện tại.",
          );
        }

        dispatch({ type: "JOB_UPDATED", job });
        if (job.status === "failed") {
          dispatch({
            type: "FAILED",
            message:
              job.error?.message ??
              "Công việc chuyển lời nói không thể hoàn tất.",
            retryKind: "upload",
          });
          return;
        }
        if (job.status === "completed") {
          await loadTranscript(meetingId, generation, job);
          return;
        }

        timerRef.current = window.setTimeout(() => {
          timerRef.current = null;
          void pollOnce(jobId, meetingId, generation, 0);
        }, pollIntervalMs);
      } catch (error) {
        if (
          generationRef.current !== generation ||
          isAbortError(error)
        ) {
          return;
        }

        const nextErrorCount = consecutiveErrors + 1;
        if (!isRetryablePollError(error) || nextErrorCount >= maxConsecutivePollErrors) {
          dispatch({
            type: "FAILED",
            message: readableError(
              error,
              "Đã mất kết nối khi kiểm tra tiến độ.",
            ),
            retryKind: "poll",
          });
          return;
        }

        dispatch({
          type: "POLL_INTERRUPTED",
          message: "Kết nối tạm thời gián đoạn. VietMeet đang thử lại.",
        });
        timerRef.current = window.setTimeout(() => {
          timerRef.current = null;
          void pollOnce(
            jobId,
            meetingId,
            generation,
            nextErrorCount,
          );
        }, pollIntervalMs);
      } finally {
        if (requestControllerRef.current === controller) {
          requestControllerRef.current = null;
        }
      }
    },
    [loadTranscript, maxConsecutivePollErrors, pollIntervalMs],
  );

  const start = useCallback(
    async ({ file, title }: StartTranscriptionInput) => {
      const generation = beginGeneration();
      const input = title ? { file, title } : { file };
      lastInputRef.current = input;
      lastIdsRef.current = null;
      dispatch({ type: "UPLOAD_STARTED" });

      const controller = new AbortController();
      uploadControllerRef.current = controller;
      try {
        const created = await uploadMeeting({
          ...input,
          signal: controller.signal,
          onProgress: (progress) => {
            if (generationRef.current === generation) {
              dispatch({ type: "UPLOAD_PROGRESS", progress });
            }
          },
        });
        if (generationRef.current !== generation) {
          return;
        }

        const initialJob: JobStatusResponse = {
          job_id: created.job_id,
          meeting_id: created.meeting_id,
          status: created.status,
          stage: created.stage,
          progress: created.progress,
          error: null,
        };
        lastIdsRef.current = {
          jobId: created.job_id,
          meetingId: created.meeting_id,
        };
        dispatch({ type: "JOB_CREATED", job: initialJob });
        void pollJob(
          created.job_id,
          created.meeting_id,
          generation,
        );
      } catch (error) {
        if (
          generationRef.current !== generation ||
          isAbortError(error)
        ) {
          return;
        }
        dispatch({
          type: "FAILED",
          message: readableError(
            error,
            "Không thể tải tệp âm thanh lên VietMeet.",
          ),
          retryKind: "upload",
        });
      } finally {
        if (uploadControllerRef.current === controller) {
          uploadControllerRef.current = null;
        }
      }
    },
    [beginGeneration, pollJob],
  );

  const retry = useCallback(() => {
    if (state.retryKind === "transcript" && lastIdsRef.current && state.job) {
      const generation = beginGeneration();
      void loadTranscript(
        lastIdsRef.current.meetingId,
        generation,
        state.job,
      );
      return;
    }
    if (state.retryKind === "poll" && lastIdsRef.current) {
      const generation = beginGeneration();
      dispatch({
        type: "JOB_UPDATED",
        job:
          state.job ?? {
            job_id: lastIdsRef.current.jobId,
            meeting_id: lastIdsRef.current.meetingId,
            status: "pending",
            stage: "queued",
            progress: 0,
            error: null,
          },
      });
      void pollJob(
        lastIdsRef.current.jobId,
        lastIdsRef.current.meetingId,
        generation,
      );
      return;
    }
    if (lastInputRef.current) {
      void start(lastInputRef.current);
    }
  }, [
    beginGeneration,
    loadTranscript,
    pollJob,
    start,
    state.job,
    state.retryKind,
  ]);

  const cancelUpload = useCallback(() => {
    beginGeneration();
    dispatch({ type: "RESET" });
  }, [beginGeneration]);

  const reset = useCallback(() => {
    beginGeneration();
    lastInputRef.current = null;
    lastIdsRef.current = null;
    dispatch({ type: "RESET" });
  }, [beginGeneration]);

  useEffect(
    () => () => {
      generationRef.current += 1;
      stopActiveOperations();
    },
    [stopActiveOperations],
  );

  return {
    state,
    start,
    retry,
    cancelUpload,
    reset,
  };
}
