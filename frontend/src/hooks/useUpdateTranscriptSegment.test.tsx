import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { updateTranscriptSegment } from "../api/client";
import type { TranscriptSegment } from "../types/api";
import { useUpdateTranscriptSegment } from "./useUpdateTranscriptSegment";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    updateTranscriptSegment: vi.fn(),
  };
});

const mockUpdateTranscriptSegment = vi.mocked(updateTranscriptSegment);

const updatedSegment: TranscriptSegment = {
  id: "segment-1",
  sequence_number: 1,
  start_time: 2,
  end_time: 5,
  text: "Nội dung đã sửa.",
  original_text: "Nội dung ban đầu.",
  is_edited: true,
  updated_at: "2026-07-30T09:05:00Z",
};

beforeEach(() => {
  mockUpdateTranscriptSegment.mockReset();
});

describe("useUpdateTranscriptSegment", () => {
  it("saves through the scoped endpoint and applies the response locally", async () => {
    const onUpdated = vi.fn();
    mockUpdateTranscriptSegment.mockResolvedValue(updatedSegment);
    const { result } = renderHook(() =>
      useUpdateTranscriptSegment("meeting-1", onUpdated),
    );

    await act(async () => {
      await expect(
        result.current.saveSegment("segment-1", "Nội dung đã sửa."),
      ).resolves.toEqual(updatedSegment);
    });

    expect(mockUpdateTranscriptSegment).toHaveBeenCalledWith(
      "meeting-1",
      "segment-1",
      "Nội dung đã sửa.",
      expect.any(AbortSignal),
    );
    expect(onUpdated).toHaveBeenCalledWith(updatedSegment);
  });

  it("does not apply a segment when the request fails", async () => {
    const onUpdated = vi.fn();
    mockUpdateTranscriptSegment.mockRejectedValue(
      new Error("Không thể lưu."),
    );
    const { result } = renderHook(() =>
      useUpdateTranscriptSegment("meeting-1", onUpdated),
    );

    await act(async () => {
      await expect(
        result.current.saveSegment("segment-1", "Nội dung đã sửa."),
      ).rejects.toThrow("Không thể lưu.");
    });

    expect(onUpdated).not.toHaveBeenCalled();
  });

  it("aborts an in-flight update when the workspace unmounts", () => {
    const capturedSignals: AbortSignal[] = [];
    mockUpdateTranscriptSegment.mockImplementation(
      (_meetingId, _segmentId, _text, signal) => {
        capturedSignals.push(signal);
        return new Promise(() => undefined);
      },
    );
    const { result, unmount } = renderHook(() =>
      useUpdateTranscriptSegment("meeting-1", vi.fn()),
    );

    void result.current.saveSegment("segment-1", "Nội dung đã sửa.");
    expect(capturedSignals[0]?.aborted).toBe(false);
    unmount();

    expect(capturedSignals[0]?.aborted).toBe(true);
  });
});
