import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, getTranscript } from "../api/client";
import type { TranscriptResponse } from "../types/api";
import { useMeetingTranscript } from "./useMeetingTranscript";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    getTranscript: vi.fn(),
  };
});

const mockGetTranscript = vi.mocked(getTranscript);

const transcript: TranscriptResponse = {
  meeting_id: "meeting-1",
  language: "vi",
  model: "small",
  segments: [
    {
      id: "segment-1",
      sequence_number: 1,
      start_time: 1,
      end_time: 3,
      text: "Nội dung cuộc họp.",
      original_text: "Nội dung cuộc họp.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
  ],
};

beforeEach(() => {
  mockGetTranscript.mockReset();
});

describe("useMeetingTranscript", () => {
  it("loads the transcript for the selected meeting", async () => {
    mockGetTranscript.mockResolvedValue(transcript);

    const { result } = renderHook(() =>
      useMeetingTranscript("meeting-1"),
    );

    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.transcript).toEqual(transcript);
    expect(result.current.error).toBeNull();
    expect(mockGetTranscript).toHaveBeenCalledWith(
      "meeting-1",
      expect.any(AbortSignal),
    );
  });

  it("exposes a safe error and retries the transcript request", async () => {
    mockGetTranscript
      .mockRejectedValueOnce(
        new ApiError("Bản ghi tạm thời chưa thể tải.", { status: 503 }),
      )
      .mockResolvedValueOnce(transcript);

    const { result } = renderHook(() =>
      useMeetingTranscript("meeting-1"),
    );

    await waitFor(() =>
      expect(result.current.error).toBe("Bản ghi tạm thời chưa thể tải."),
    );

    await act(async () => {
      await result.current.refetch();
    });

    expect(result.current.transcript).toEqual(transcript);
    expect(result.current.error).toBeNull();
    expect(mockGetTranscript).toHaveBeenCalledTimes(2);
  });

  it("identifies a meeting that no longer exists", async () => {
    mockGetTranscript.mockRejectedValue(
      new ApiError("The meeting was not found.", {
        status: 404,
        code: "meeting_not_found",
      }),
    );

    const { result } = renderHook(() =>
      useMeetingTranscript("meeting-1"),
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isNotFound).toBe(true);
    expect(result.current.error).toBe("The meeting was not found.");
  });

  it("applies a saved segment locally without refetching the transcript", async () => {
    mockGetTranscript.mockResolvedValue(transcript);
    const { result } = renderHook(() =>
      useMeetingTranscript("meeting-1"),
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const updatedSegment = {
      ...transcript.segments[0],
      text: "Nội dung đã chỉnh sửa.",
      is_edited: true,
      updated_at: "2026-07-30T09:05:00Z",
    };

    act(() => result.current.applySegmentUpdate(updatedSegment));

    expect(result.current.transcript?.segments[0]).toEqual(updatedSegment);
    expect(mockGetTranscript).toHaveBeenCalledTimes(1);
  });
});
