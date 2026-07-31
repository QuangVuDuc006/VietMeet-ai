import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as apiClient from "../../api/client";
import type { MeetingSummary } from "../../types/api";
import { MeetingHistory } from "./MeetingHistory";

const baseMeeting: MeetingSummary = {
  id: "meeting-1",
  title: "Weekly sync",
  original_filename: "weekly-sync.wav",
  duration_seconds: 192,
  status: "completed",
  current_stage: "transcript_completed",
  progress: 100,
  error_code: null,
  error_message: null,
  segment_count: 24,
  created_at: "2026-07-29T10:00:00Z",
  updated_at: "2026-07-29T10:03:00Z",
  completed_at: "2026-07-29T10:03:00Z",
  processing_duration_seconds: 180,
  archived_at: null,
};

const defaultProps = {
  meetings: [] as MeetingSummary[],
  isLoading: false,
  error: null,
  onRetry: vi.fn(),
  onUpload: vi.fn(),
  onOpenMeeting: vi.fn(),
  onRetryAccepted: vi.fn(),
  onRetryMissing: vi.fn(),
  onDeleted: vi.fn(),
  onArchived: vi.fn(),
  onRestored: vi.fn(),
};

describe("MeetingHistory", () => {
  it("renders skeleton rows while the first request is loading", () => {
    render(<MeetingHistory {...defaultProps} isLoading />);

    expect(
      screen.getByRole("status", {
        name: "Đang tải lịch sử cuộc họp",
      }),
    ).toBeInTheDocument();
  });

  it("renders an actionable empty state", async () => {
    const user = userEvent.setup();
    const onUpload = vi.fn();
    render(<MeetingHistory {...defaultProps} onUpload={onUpload} />);

    expect(
      screen.getByRole("heading", { name: "Chưa có cuộc họp nào" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Tải âm thanh đầu tiên" }));
    expect(onUpload).toHaveBeenCalledTimes(1);
  });

  it("can render an empty archive without an upload action", () => {
    render(
      <MeetingHistory
        {...defaultProps}
        emptyTitle="Chưa có cuộc họp lưu trữ"
        showUploadAction={false}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Chưa có cuộc họp lưu trữ" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Tải âm thanh đầu tiên" }),
    ).not.toBeInTheDocument();
  });

  it("renders an error state whose retry action refetches", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <MeetingHistory
        {...defaultProps}
        error="Máy chủ tạm thời không phản hồi."
        onRetry={onRetry}
      />,
    );

    expect(
      screen.getByText("Máy chủ tạm thời không phản hồi."),
    ).toHaveAttribute("role", "alert");
    await user.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders meeting history as a semantic table", () => {
    render(
      <MeetingHistory {...defaultProps} meetings={[baseMeeting]} />,
    );

    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Cuộc họp" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Weekly sync")).toBeVisible();
    expect(screen.getByText("weekly-sync.wav")).toBeVisible();
  });

  it("selects eligible recordings on the current page and disables active jobs", async () => {
    const user = userEvent.setup();
    const onVisibleChange = vi.fn();
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[
          baseMeeting,
          {
            ...baseMeeting,
            id: "processing-meeting",
            title: "Đang xử lý",
            status: "processing",
          },
        ]}
        selection={{
          selectedIds: new Set(),
          onMeetingChange: vi.fn(),
          onVisibleChange,
        }}
      />,
    );

    expect(
      screen.getByRole("checkbox", {
        name: "Không thể chọn Đang xử lý khi bản ghi đang xử lý",
      }),
    ).toBeDisabled();
    await user.click(
      screen.getByRole("checkbox", {
        name: "Chọn tất cả bản ghi có thể thao tác trên trang này",
      }),
    );
    expect(onVisibleChange).toHaveBeenCalledWith(["meeting-1"], true);
  });

  it("falls back to the original filename when title is missing", () => {
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[{ ...baseMeeting, title: null }]}
      />,
    );

    expect(screen.getByText("weekly-sync.wav")).toBeVisible();
    expect(screen.getByText("Tên lấy từ tệp gốc")).toBeVisible();
  });

  it("renders a localized stage and accessible progress for processing", () => {
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[
          {
            ...baseMeeting,
            status: "processing",
            current_stage: "speech_to_text",
            progress: 58,
            segment_count: 0,
            completed_at: null,
          },
        ]}
      />,
    );

    expect(screen.getByText("Đang xử lý")).toBeVisible();
    expect(screen.getByText("Đang nhận dạng giọng nói")).toBeVisible();
    expect(
      screen.getByRole("progressbar", {
        name: "Tiến độ xử lý Weekly sync",
      }),
    ).toHaveAttribute("aria-valuenow", "58");
    expect(screen.queryByText("speech_to_text")).not.toBeInTheDocument();
  });

  it("shows segment count only for a completed meeting", () => {
    render(
      <MeetingHistory {...defaultProps} meetings={[baseMeeting]} />,
    );

    expect(screen.getByText("24 phân đoạn")).toBeVisible();
    expect(screen.getByText("Hoàn tất")).toBeVisible();
  });

  it("opens a completed meeting from an explicit keyboard-accessible action", async () => {
    const user = userEvent.setup();
    const onOpenMeeting = vi.fn();
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[baseMeeting]}
        onOpenMeeting={onOpenMeeting}
      />,
    );

    const openButton = screen.getByRole("button", {
      name: "Mở chi tiết Weekly sync",
    });
    openButton.focus();
    await user.keyboard("{Enter}");

    expect(onOpenMeeting).toHaveBeenCalledWith(baseMeeting);
  });

  it("opens the overflow menu, closes with Escape, and confirms before delete", async () => {
    const user = userEvent.setup();
    render(<MeetingHistory {...defaultProps} meetings={[baseMeeting]} />);

    const trigger = screen.getByRole("button", { name: "Thao tác với Weekly sync" });
    await user.click(trigger);
    expect(screen.getByRole("menu", { name: "Thao tác với Weekly sync" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Chia sẻ" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: "Thao tác với Weekly sync" })).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "Xóa cuộc họp" }));
    expect(screen.getByRole("dialog", { name: "Xóa cuộc họp này?" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("archives and restores a terminal meeting from the overflow menu", async () => {
    const user = userEvent.setup();
    const onArchived = vi.fn();
    const onRestored = vi.fn();
    vi.spyOn(apiClient, "archiveMeeting").mockResolvedValueOnce({
      meeting_id: "meeting-1",
      archived_at: "2026-07-31T10:00:00Z",
    });
    const { rerender } = render(
      <MeetingHistory
        {...defaultProps}
        meetings={[baseMeeting]}
        onArchived={onArchived}
        onRestored={onRestored}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Thao tác với Weekly sync" }));
    await user.click(screen.getByRole("menuitem", { name: "Chuyển vào lưu trữ" }));
    expect(onArchived).toHaveBeenCalledWith("meeting-1", "2026-07-31T10:00:00Z");

    vi.spyOn(apiClient, "restoreMeeting").mockResolvedValueOnce({
      meeting_id: "meeting-1",
      archived_at: null,
    });
    rerender(
      <MeetingHistory
        {...defaultProps}
        meetings={[{ ...baseMeeting, archived_at: "2026-07-31T10:00:00Z" }]}
        onArchived={onArchived}
        onRestored={onRestored}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Thao tác với Weekly sync" }));
    await user.click(screen.getByRole("menuitem", { name: "Khôi phục khỏi lưu trữ" }));
    expect(onRestored).toHaveBeenCalledWith("meeting-1");
  });

  it("keeps processing meetings closed but allows failed meeting detail", async () => {
    const user = userEvent.setup();
    const onOpenMeeting = vi.fn();
    const failedMeeting = {
      ...baseMeeting,
      id: "failed-meeting",
      status: "failed" as const,
    };
    render(
      <MeetingHistory
        {...defaultProps}
        onOpenMeeting={onOpenMeeting}
        meetings={[
          {
            ...baseMeeting,
            id: "processing-meeting",
            status: "processing",
          },
          failedMeeting,
        ]}
      />,
    );

    expect(
      screen.getAllByRole("button", { name: "Mở chi tiết Weekly sync" }),
    ).toHaveLength(1);
    await user.click(
      screen.getByRole("button", { name: "Mở chi tiết Weekly sync" }),
    );
    expect(onOpenMeeting).toHaveBeenCalledWith(failedMeeting);
  });

  it("shows the safe error message for a failed meeting", () => {
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[
          {
            ...baseMeeting,
            status: "failed",
            current_stage: "speech_to_text",
            progress: 61,
            error_code: "TRANSCRIPTION_FAILED",
            error_message: "Không thể nhận dạng tệp âm thanh này.",
            segment_count: 0,
            completed_at: null,
          },
        ]}
      />,
    );

    expect(screen.getByText("Thất bại")).toBeVisible();
    expect(
      screen.getByText("Không thể nhận dạng tệp âm thanh này."),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    ).toBeVisible();
  });

  it("does not show retry for pending, processing, or completed meetings", () => {
    render(
      <MeetingHistory
        {...defaultProps}
        meetings={[
          { ...baseMeeting, id: "pending", status: "pending" },
          {
            ...baseMeeting,
            id: "processing",
            status: "processing",
          },
          baseMeeting,
        ]}
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Thử lại xử lý" }),
    ).not.toBeInTheDocument();
  });
});
