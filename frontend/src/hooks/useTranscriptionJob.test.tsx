import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  getJobStatus,
  getTranscript,
  uploadMeeting,
} from "../api/client";
import type {
  JobStatusResponse,
  MeetingUploadResponse,
  TranscriptResponse,
} from "../types/api";
import { useTranscriptionJob } from "./useTranscriptionJob";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    uploadMeeting: vi.fn(),
    getJobStatus: vi.fn(),
    getTranscript: vi.fn(),
  };
});

const mockUploadMeeting = vi.mocked(uploadMeeting);
const mockGetJobStatus = vi.mocked(getJobStatus);
const mockGetTranscript = vi.mocked(getTranscript);

const created: MeetingUploadResponse = {
  meeting_id: "meeting-1",
  job_id: "job-1",
  status: "pending",
  stage: "queued",
  progress: 0,
};

const pendingJob: JobStatusResponse = {
  job_id: "job-1",
  meeting_id: "meeting-1",
  status: "running",
  stage: "speech_to_text",
  progress: 55,
  error: null,
};

const completedJob: JobStatusResponse = {
  ...pendingJob,
  status: "completed",
  stage: "transcript_completed",
  progress: 100,
};

const completedTranscript: TranscriptResponse = {
  meeting_id: "meeting-1",
  language: "vi",
  model: "small",
  segments: [
    {
      id: "segment-1",
      sequence_number: 1,
      start_time: 0,
      end_time: 1.5,
      text: "Xin chào.",
      original_text: "Xin chào.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
  ],
};

function file(name = "interview.wav"): File {
  return new File(["audio"], name, { type: "audio/wav" });
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, resolve, reject };
}

function expectSignalAborted(
  signal: AbortSignal | null,
  expected: boolean,
): void {
  if (!signal) {
    throw new Error("Expected an AbortSignal to be captured.");
  }
  expect(signal.aborted).toBe(expected);
}

afterEach(() => {
  vi.useRealTimers();
});

beforeEach(() => {
  mockUploadMeeting.mockReset();
  mockGetJobStatus.mockReset();
  mockGetTranscript.mockReset();
});

describe("useTranscriptionJob", () => {
  it("never overlaps status requests", async () => {
    vi.useFakeTimers();
    const firstStatus = deferred<JobStatusResponse>();
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus
      .mockImplementationOnce(() => firstStatus.promise)
      .mockResolvedValueOnce(completedJob);
    mockGetTranscript.mockResolvedValue(completedTranscript);
    const { result } = renderHook(() =>
      useTranscriptionJob({ pollIntervalMs: 1_000 }),
    );

    await act(async () => {
      await result.current.start({ file: file() });
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      firstStatus.resolve(pendingJob);
      await firstStatus.promise;
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(2);
  });

  it("retries a temporary HTTP status failure without overlapping", async () => {
    vi.useFakeTimers();
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus
      .mockRejectedValueOnce(
        new ApiError("Máy chủ tạm thời bận.", { status: 503 }),
      )
      .mockResolvedValueOnce(completedJob);
    mockGetTranscript.mockResolvedValue(completedTranscript);
    const { result } = renderHook(() =>
      useTranscriptionJob({ pollIntervalMs: 1_000 }),
    );

    await act(async () => {
      await result.current.start({ file: file() });
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(1);
    expect(result.current.state.connectionMessage).not.toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(mockGetJobStatus).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
    await waitFor(() => expect(result.current.state.phase).toBe("completed"));
  });

  it("loads the real transcript after a completed job", async () => {
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus.mockResolvedValue(completedJob);
    mockGetTranscript.mockResolvedValue(completedTranscript);
    const { result } = renderHook(() => useTranscriptionJob());

    await act(async () => {
      await result.current.start({ file: file() });
    });

    await waitFor(() => expect(result.current.state.phase).toBe("completed"));
    expect(result.current.state.transcript).toEqual(completedTranscript);
    expect(mockGetTranscript).toHaveBeenCalledWith(
      "meeting-1",
      expect.any(AbortSignal),
    );
  });

  it("uses an empty real transcript as the no-speech terminal state", async () => {
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus.mockResolvedValue({
      ...completedJob,
      stage: "no_speech",
    });
    mockGetTranscript.mockResolvedValue({
      ...completedTranscript,
      segments: [],
    });
    const { result } = renderHook(() => useTranscriptionJob());

    await act(async () => {
      await result.current.start({ file: file("silence.wav") });
    });

    await waitFor(() => expect(result.current.state.phase).toBe("no-speech"));
    expect(result.current.state.job?.progress).toBe(100);
  });

  it("shows the backend failure and makes the flow retry-ready", async () => {
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus.mockResolvedValue({
      ...pendingJob,
      status: "failed",
      stage: "speech_to_text",
      error: {
        code: "transcription_failed",
        message: "Không thể nhận dạng tệp âm thanh.",
      },
    });
    const { result } = renderHook(() => useTranscriptionJob());

    await act(async () => {
      await result.current.start({ file: file() });
    });

    await waitFor(() => expect(result.current.state.phase).toBe("failed"));
    expect(result.current.state.errorMessage).toBe(
      "Không thể nhận dạng tệp âm thanh.",
    );

    mockGetJobStatus.mockResolvedValue(completedJob);
    mockGetTranscript.mockResolvedValue(completedTranscript);
    await act(async () => {
      result.current.retry();
    });
    await waitFor(() => expect(result.current.state.phase).toBe("completed"));
    expect(mockUploadMeeting).toHaveBeenCalledTimes(2);
  });

  it("aborts in-flight polling and ignores completion after unmount", async () => {
    const pendingStatus = deferred<JobStatusResponse>();
    let receivedSignal: AbortSignal | null = null;
    mockUploadMeeting.mockResolvedValue(created);
    mockGetJobStatus.mockImplementation((_jobId, signal) => {
      receivedSignal = signal;
      return pendingStatus.promise;
    });
    const { result, unmount } = renderHook(() => useTranscriptionJob());

    await act(async () => {
      await result.current.start({ file: file() });
    });
    expectSignalAborted(receivedSignal, false);

    unmount();
    expectSignalAborted(receivedSignal, true);
    await act(async () => {
      pendingStatus.resolve(completedJob);
      await pendingStatus.promise;
    });
    expect(mockGetTranscript).not.toHaveBeenCalled();
  });

  it("aborts an in-flight XHR upload and returns to the ready state", async () => {
    const pendingUpload = deferred<MeetingUploadResponse>();
    let receivedSignal: AbortSignal | null = null;
    mockUploadMeeting.mockImplementation(({ signal }) => {
      receivedSignal = signal;
      return pendingUpload.promise;
    });
    const { result } = renderHook(() => useTranscriptionJob());

    act(() => {
      void result.current.start({ file: file() });
    });
    expect(result.current.state.phase).toBe("uploading");
    expectSignalAborted(receivedSignal, false);

    act(() => {
      result.current.cancelUpload();
    });

    expectSignalAborted(receivedSignal, true);
    expect(result.current.state.phase).toBe("idle");
    await act(async () => {
      pendingUpload.resolve(created);
      await pendingUpload.promise;
    });
    expect(mockGetJobStatus).not.toHaveBeenCalled();
  });

  it("ignores a stale upload response after a newer generation starts", async () => {
    const staleUpload = deferred<MeetingUploadResponse>();
    mockUploadMeeting
      .mockImplementationOnce(() => staleUpload.promise)
      .mockResolvedValueOnce({
        ...created,
        meeting_id: "meeting-2",
        job_id: "job-2",
      });
    mockGetJobStatus.mockResolvedValue({
      ...completedJob,
      meeting_id: "meeting-2",
      job_id: "job-2",
    });
    mockGetTranscript.mockResolvedValue({
      ...completedTranscript,
      meeting_id: "meeting-2",
    });
    const { result } = renderHook(() => useTranscriptionJob());

    let staleStart!: Promise<void>;
    act(() => {
      staleStart = result.current.start({ file: file("first.wav") });
    });
    await act(async () => {
      await result.current.start({ file: file("second.wav") });
    });
    await act(async () => {
      staleUpload.resolve(created);
      await staleStart;
    });

    expect(mockGetJobStatus).toHaveBeenCalledTimes(1);
    expect(mockGetJobStatus).toHaveBeenCalledWith(
      "job-2",
      expect.any(AbortSignal),
    );
  });
});
