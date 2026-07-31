import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../../api/client";
import type { MeetingSummary } from "../../types/api";
import { BulkRecordingActions } from "./BulkRecordingActions";

const meetings: MeetingSummary[] = [
  {
    id: "meeting-1",
    title: "Weekly sync",
    original_filename: "weekly-sync.mp3",
    duration_seconds: 120,
    status: "completed",
    current_stage: "completed",
    progress: 100,
    error_code: null,
    error_message: null,
    segment_count: 12,
    created_at: "2026-07-30T08:00:00Z",
    updated_at: "2026-07-30T08:02:00Z",
    completed_at: "2026-07-30T08:02:00Z",
    processing_duration_seconds: 120,
    archived_at: null,
  },
  {
    id: "meeting-2",
    title: "Planning",
    original_filename: "planning.mp3",
    duration_seconds: 80,
    status: "failed",
    current_stage: "speech_to_text",
    progress: 48,
    error_code: "TRANSCRIPTION_FAILED",
    error_message: "Không thể xử lý.",
    segment_count: 0,
    created_at: "2026-07-30T09:00:00Z",
    updated_at: "2026-07-30T09:01:00Z",
    completed_at: null,
    processing_duration_seconds: 60,
    archived_at: null,
  },
];

afterEach(() => {
  vi.restoreAllMocks();
});

describe("BulkRecordingActions", () => {
  it("archives every selected recording through the real archive contract", async () => {
    const user = userEvent.setup();
    const onArchived = vi.fn();
    const onSelectionChange = vi.fn();
    vi.spyOn(apiClient, "archiveMeeting")
      .mockResolvedValueOnce({
        meeting_id: "meeting-1",
        archived_at: "2026-07-31T10:00:00Z",
      })
      .mockResolvedValueOnce({
        meeting_id: "meeting-2",
        archived_at: "2026-07-31T10:00:01Z",
      });

    render(
      <BulkRecordingActions
        meetings={meetings}
        onArchived={onArchived}
        onDeleted={vi.fn()}
        onSelectionChange={onSelectionChange}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Lưu trữ" }));

    await waitFor(() => expect(onArchived).toHaveBeenCalledTimes(1));
    expect(apiClient.archiveMeeting).toHaveBeenCalledTimes(2);
    expect(onArchived).toHaveBeenCalledWith([
      {
        meetingId: "meeting-1",
        archivedAt: "2026-07-31T10:00:00Z",
      },
      {
        meetingId: "meeting-2",
        archivedAt: "2026-07-31T10:00:01Z",
      },
    ]);
    expect(onSelectionChange).toHaveBeenCalledWith([]);
  });

  it("requires confirmation before permanently deleting selected recordings", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    const onSelectionChange = vi.fn();
    vi.spyOn(apiClient, "deleteMeeting").mockResolvedValue(undefined);

    render(
      <BulkRecordingActions
        meetings={meetings}
        onArchived={vi.fn()}
        onDeleted={onDeleted}
        onSelectionChange={onSelectionChange}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Xóa" }));
    expect(
      screen.getByRole("dialog", { name: "Xóa 2 bản ghi đã chọn?" }),
    ).toBeVisible();
    expect(apiClient.deleteMeeting).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Xóa 2 bản ghi" }));
    await waitFor(() =>
      expect(onDeleted).toHaveBeenCalledWith(["meeting-1", "meeting-2"]),
    );
    expect(apiClient.deleteMeeting).toHaveBeenCalledTimes(2);
    expect(onSelectionChange).toHaveBeenCalledWith([]);
  });

  it("keeps only failed archive requests selected for retry", async () => {
    const user = userEvent.setup();
    const onArchived = vi.fn();
    const onSelectionChange = vi.fn();
    vi.spyOn(apiClient, "archiveMeeting")
      .mockResolvedValueOnce({
        meeting_id: "meeting-1",
        archived_at: "2026-07-31T10:00:00Z",
      })
      .mockRejectedValueOnce(
        new apiClient.ApiError("Máy chủ tạm thời bận.", { status: 503 }),
      );

    render(
      <BulkRecordingActions
        meetings={meetings}
        onArchived={onArchived}
        onDeleted={vi.fn()}
        onSelectionChange={onSelectionChange}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Lưu trữ" }));

    await waitFor(() =>
      expect(onSelectionChange).toHaveBeenCalledWith(["meeting-2"]),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Đã lưu trữ 1/2 bản ghi. Máy chủ tạm thời bận.",
    );
  });

  it("treats an already deleted recording as a successful bulk delete", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    vi.spyOn(apiClient, "deleteMeeting")
      .mockRejectedValueOnce(
        new apiClient.ApiError("Không tìm thấy bản ghi.", { status: 404 }),
      )
      .mockResolvedValueOnce(undefined);

    render(
      <BulkRecordingActions
        meetings={meetings}
        onArchived={vi.fn()}
        onDeleted={onDeleted}
        onSelectionChange={vi.fn()}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Xóa" }));
    await user.click(screen.getByRole("button", { name: "Xóa 2 bản ghi" }));

    await waitFor(() =>
      expect(onDeleted).toHaveBeenCalledWith(["meeting-1", "meeting-2"]),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
