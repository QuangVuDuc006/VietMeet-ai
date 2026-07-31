import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { MeetingSummary } from "../types/api";
import { DashboardOverview, ProcessingQueue } from "./DashboardOverview";

const completedMeeting: MeetingSummary = {
  id: "meeting-completed",
  title: "Họp kế hoạch",
  original_filename: "ke-hoach.wav",
  duration_seconds: 3_600,
  status: "completed",
  current_stage: "transcript_completed",
  progress: 100,
  error_code: null,
  error_message: null,
  segment_count: 8,
  created_at: "2026-07-30T10:00:00Z",
  updated_at: "2026-07-30T10:05:00Z",
  completed_at: "2026-07-30T10:05:00Z",
  processing_duration_seconds: 120,
};

const processingMeeting: MeetingSummary = {
  ...completedMeeting,
  id: "meeting-processing",
  title: "Phỏng vấn ứng viên",
  duration_seconds: 1_800,
  status: "processing",
  current_stage: "speech_to_text",
  progress: 65,
  segment_count: 0,
  completed_at: null,
};

describe("DashboardOverview", () => {
  it("derives statistics from real meeting records", () => {
    render(
      <DashboardOverview
        meetings={[completedMeeting, processingMeeting]}
        isLoading={false}
      />,
    );

    expect(screen.getByText("Tổng bản ghi").nextElementSibling).toHaveTextContent("2");
    expect(screen.getByText("Đang xử lý").nextElementSibling).toHaveTextContent("1");
    expect(screen.getByText("Đã hoàn tất").nextElementSibling).toHaveTextContent("1");
    expect(screen.getByText("Tổng thời lượng").nextElementSibling).toHaveTextContent("1g 30p");
  });

  it("shows only real active work in the processing queue", () => {
    render(
      <ProcessingQueue meetings={[completedMeeting, processingMeeting]} />,
    );

    expect(screen.getByText("Phỏng vấn ứng viên")).toBeVisible();
    expect(
      screen.getByRole("progressbar", {
        name: "Tiến độ Phỏng vấn ứng viên",
      }),
    ).toHaveAttribute("aria-valuenow", "65");
    expect(screen.queryByText("Họp kế hoạch")).not.toBeInTheDocument();
  });
});
