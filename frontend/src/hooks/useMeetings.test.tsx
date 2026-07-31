import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, getMeetings } from "../api/client";
import type { MeetingSummary } from "../types/api";
import { useMeetings } from "./useMeetings";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    getMeetings: vi.fn(),
  };
});

const mockGetMeetings = vi.mocked(getMeetings);

const meetings: MeetingSummary[] = [
  {
    id: "meeting-1",
    title: "Weekly sync",
    original_filename: "weekly-sync.wav",
    duration_seconds: 90.5,
    status: "completed",
    current_stage: "transcript_completed",
    progress: 100,
    error_code: null,
    error_message: null,
    segment_count: 3,
    created_at: "2026-07-29T10:00:00Z",
    updated_at: "2026-07-29T10:05:00Z",
    completed_at: "2026-07-29T10:05:00Z",
    processing_duration_seconds: null,
    archived_at: null,
  },
];

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  mockGetMeetings.mockReset();
});

describe("useMeetings", () => {
  it("starts in a loading state", () => {
    mockGetMeetings.mockReturnValue(deferred<MeetingSummary[]>().promise);

    const { result } = renderHook(() => useMeetings());

    expect(result.current.isLoading).toBe(true);
    expect(result.current.meetings).toEqual([]);
    expect(result.current.error).toBeNull();
  });

  it("returns meetings after a successful request", async () => {
    mockGetMeetings.mockResolvedValue(meetings);

    const { result } = renderHook(() => useMeetings());

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.meetings).toEqual(meetings);
    expect(result.current.error).toBeNull();
    expect(mockGetMeetings).toHaveBeenCalledWith(
      expect.any(AbortSignal),
      { includeArchived: true },
    );
  });

  it("returns a readable error when the request fails", async () => {
    mockGetMeetings.mockRejectedValue(
      new ApiError("The meeting list could not be loaded.", { status: 503 }),
    );

    const { result } = renderHook(() => useMeetings());

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.meetings).toEqual([]);
    expect(result.current.error).toBe(
      "The meeting list could not be loaded.",
    );
  });

  it("refetches the meeting list", async () => {
    mockGetMeetings
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce(meetings);
    const { result } = renderHook(() => useMeetings());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.refetch();
    });

    expect(mockGetMeetings).toHaveBeenCalledTimes(2);
    expect(result.current.meetings).toEqual(meetings);
    expect(result.current.isLoading).toBe(false);
  });

  it("removes a deleted meeting and does not restore it from a stale refetch", async () => {
    mockGetMeetings.mockResolvedValue(meetings);
    const { result } = renderHook(() => useMeetings());
    await waitFor(() => expect(result.current.meetings).toEqual(meetings));

    act(() => {
      result.current.removeMeeting("meeting-1");
    });
    expect(result.current.meetings).toEqual([]);

    await act(async () => {
      await result.current.refetch();
    });
    expect(result.current.meetings).toEqual([]);
  });

  it("updates only the accepted retry to a clean queued state", async () => {
    const failedMeeting: MeetingSummary = {
      ...meetings[0],
      status: "failed",
      current_stage: "speech_to_text",
      progress: 61,
      error_code: "transcription_failed",
      error_message: "Không thể xử lý.",
      completed_at: null,
    };
    const unrelatedMeeting = { ...meetings[0], id: "meeting-2" };
    mockGetMeetings.mockResolvedValue([
      failedMeeting,
      unrelatedMeeting,
    ]);
    const { result } = renderHook(() => useMeetings());
    await waitFor(() =>
      expect(result.current.meetings).toHaveLength(2),
    );

    act(() => {
      result.current.markMeetingRetryAccepted("meeting-1");
    });

    expect(result.current.meetings[0]).toMatchObject({
      id: "meeting-1",
      status: "pending",
      current_stage: "queued",
      progress: 0,
      error_code: null,
      error_message: null,
      segment_count: 0,
      completed_at: null,
    });
    expect(result.current.meetings[1]).toEqual(unrelatedMeeting);
  });

  it("moves meetings into and out of the archive optimistically", async () => {
    mockGetMeetings.mockResolvedValue(meetings);
    const { result } = renderHook(() => useMeetings());
    await waitFor(() => expect(result.current.meetings).toHaveLength(1));

    act(() => {
      result.current.markMeetingArchived("meeting-1", "2026-07-31T10:00:00Z");
    });
    expect(result.current.meetings[0].archived_at).toBe("2026-07-31T10:00:00Z");

    act(() => {
      result.current.markMeetingRestored("meeting-1");
    });
    expect(result.current.meetings[0].archived_at).toBeNull();
  });
});
