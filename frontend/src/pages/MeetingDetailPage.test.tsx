import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { MeetingSummary, TranscriptResponse } from "../types/api";
import { useMeetingTranscript } from "../hooks/useMeetingTranscript";
import { MeetingDetailPage } from "./MeetingDetailPage";

vi.mock("../hooks/useMeetingTranscript", () => ({
  useMeetingTranscript: vi.fn(),
}));

const mockUseMeetingTranscript = vi.mocked(useMeetingTranscript);

const meeting: MeetingSummary = {
  id: "meeting-1",
  title: "Họp kế hoạch quý",
  original_filename: "ke-hoach-quy.wav",
  duration_seconds: 125,
  status: "completed",
  current_stage: "transcript_completed",
  progress: 100,
  error_code: null,
  error_message: null,
  segment_count: 2,
  created_at: "2026-07-29T10:00:00Z",
  updated_at: "2026-07-29T10:03:00Z",
  completed_at: "2026-07-29T10:03:00Z",
  processing_duration_seconds: null,
};

const transcript: TranscriptResponse = {
  meeting_id: "meeting-1",
  language: "vi",
  model: "small",
  segments: [
    {
      id: "segment-1",
      sequence_number: 1,
      start_time: 2,
      end_time: 5,
      text: "Bắt đầu cuộc họp.",
      original_text: "Bắt đầu cuộc họp.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
    {
      id: "segment-2",
      sequence_number: 2,
      start_time: 5,
      end_time: 9,
      text: "Thảo luận kế hoạch quý.",
      original_text: "Thảo luận kế hoạch quý.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
  ],
};

const searchTranscript: TranscriptResponse = {
  ...transcript,
  segments: [
    {
      id: "search-segment-1",
      sequence_number: 1,
      start_time: 2,
      end_time: 5,
      text: "Kế hoạch quý cần kế hoạch quý rõ ràng.",
      original_text: "Kế hoạch quý cần kế hoạch quý rõ ràng.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
    {
      id: "search-segment-2",
      sequence_number: 2,
      start_time: 5,
      end_time: 9,
      text: "Kế hoạch quý tiếp theo.",
      original_text: "Kế hoạch quý tiếp theo.",
      is_edited: false,
      updated_at: "2026-07-30T09:00:00Z",
    },
  ],
};

function transcriptState(
  overrides: Partial<ReturnType<typeof useMeetingTranscript>> = {},
): ReturnType<typeof useMeetingTranscript> {
  return {
    transcript,
    isLoading: false,
    error: null,
    isNotFound: false,
    refetch: vi.fn(async () => undefined),
    applySegmentUpdate: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  mockUseMeetingTranscript.mockReturnValue(transcriptState());
});

describe("MeetingDetailPage", () => {
  it("renders meeting metadata and streams audio from the meeting endpoint", () => {
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );

    expect(
      screen.getByRole("heading", { name: "Họp kế hoạch quý", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("ke-hoach-quy.wav")).toHaveLength(2);
    expect(screen.getByText("2 phút 5 giây")).toBeVisible();
    expect(screen.getByText("2 phân đoạn")).toBeVisible();
    expect(screen.getByText("Hoàn tất")).toBeVisible();
    expect(screen.getByText("Coming soon")).toBeVisible();
    expect(container.querySelector("audio")).toHaveAttribute(
      "src",
      "/api/v1/meetings/meeting-1/audio",
    );
  });

  it("shows recovery only for a failed meeting and keeps delete available", () => {
    const failedMeeting: MeetingSummary = {
      ...meeting,
      status: "failed",
      current_stage: "speech_to_text",
      progress: 61,
      error_code: "transcription_failed",
      error_message: "Không thể xử lý tệp âm thanh này.",
      segment_count: 0,
      completed_at: null,
    };
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({
        transcript: null,
        error: "The transcript is unavailable because processing failed.",
      }),
    );

    const { rerender } = render(
      <MeetingDetailPage meeting={failedMeeting} onBack={vi.fn()} />,
    );

    expect(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    ).toBeVisible();
    expect(screen.getByText("Thử lại từ audio gốc")).toBeVisible();
    expect(
      screen.getByText("Không thể xử lý tệp âm thanh này."),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Xóa cuộc họp" }),
    ).toBeVisible();
    expect(
      screen.queryByText(
        "The transcript is unavailable because processing failed.",
      ),
    ).not.toBeInTheDocument();

    rerender(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    expect(
      screen.queryByRole("button", { name: "Thử lại xử lý" }),
    ).not.toBeInTheDocument();
  });

  it("shows transcript skeleton rows without hiding audio", () => {
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({
        transcript: null,
        isLoading: true,
      }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );

    expect(
      screen.getByRole("status", { name: "Đang tải bản ghi cuộc họp" }),
    ).toBeInTheDocument();
    expect(container.querySelector("audio")).toBeInTheDocument();
  });

  it("keeps audio visible when transcript fails and retries independently", async () => {
    const user = userEvent.setup();
    const refetch = vi.fn(async () => undefined);
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({
        transcript: null,
        error: "Máy chủ tạm thời không phản hồi.",
        refetch,
      }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );

    expect(container.querySelector("audio")).toBeInTheDocument();
    expect(
      screen.getByText("Máy chủ tạm thời không phản hồi."),
    ).toHaveAttribute("role", "alert");
    await user.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("seeks audio from a transcript segment and marks the active segment", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the stored meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });

    const secondSegment = screen.getByRole("button", {
      name: /Đi đến 00:05.0: Thảo luận kế hoạch quý/,
    });
    await user.click(secondSegment);
    expect(audio.currentTime).toBe(5);
    expect(secondSegment).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("Đang phát")).toBeVisible();

    audio.currentTime = 3;
    fireEvent.timeUpdate(audio);
    expect(
      screen.getByRole("button", { name: /Đi đến 00:02.0/ }),
    ).toHaveAttribute("aria-current", "true");
    expect(secondSegment).not.toHaveAttribute("aria-current");
  });

  it("counts and highlights every transcript occurrence", async () => {
    const user = userEvent.setup();
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );

    await user.type(
      screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }),
      "KẾ HOẠCH QUÝ",
    );

    const matches = container.querySelectorAll("mark.transcript-match");
    expect(matches).toHaveLength(3);
    expect(screen.getByText("1 / 3")).toBeVisible();
    expect(matches[0]).toHaveClass("transcript-match--selected");
    expect(matches[0]).toHaveAttribute(
      "aria-label",
      "Kết quả tìm kiếm hiện tại: Kế hoạch quý",
    );
    expect(matches[1]).not.toHaveClass("transcript-match--selected");
  });

  it("navigates occurrences with wrapping, seeks audio, and preserves playback state", async () => {
    const user = userEvent.setup();
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the stored meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });
    const play = vi.spyOn(audio, "play");
    const pause = vi.spyOn(audio, "pause");
    const input = screen.getByRole("searchbox", {
      name: "Tìm trong bản ghi",
    });

    await user.type(input, "kế hoạch quý");
    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );
    expect(audio.currentTime).toBe(2);
    expect(screen.getByText("2 / 3")).toBeVisible();
    expect(input).toHaveFocus();

    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );
    expect(audio.currentTime).toBe(5);
    expect(screen.getByText("3 / 3")).toBeVisible();

    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );
    expect(audio.currentTime).toBe(2);
    expect(screen.getByText("1 / 3")).toBeVisible();

    await user.click(
      screen.getByRole("button", { name: "Kết quả trước" }),
    );
    expect(audio.currentTime).toBe(5);
    expect(screen.getByText("3 / 3")).toBeVisible();
    expect(play).not.toHaveBeenCalled();
    expect(pause).not.toHaveBeenCalled();
  });

  it("supports search keyboard navigation and clearing without losing focus", async () => {
    const user = userEvent.setup();
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const input = screen.getByRole("searchbox", {
      name: "Tìm trong bản ghi",
    });

    await user.type(input, "kế hoạch quý");
    await user.keyboard("{Enter}");
    expect(screen.getByText("2 / 3")).toBeVisible();
    expect(input).toHaveFocus();

    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(screen.getByText("1 / 3")).toBeVisible();
    expect(input).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(input).toHaveValue("");
    expect(container.querySelectorAll("mark")).toHaveLength(0);
    expect(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    ).toBeDisabled();
    expect(input).toHaveFocus();
  });

  it("selects and seeks the occurrence clicked inside a segment", async () => {
    const user = userEvent.setup();
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the stored meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });
    await user.type(
      screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }),
      "kế hoạch quý",
    );
    const matches = container.querySelectorAll<HTMLElement>(
      "mark.transcript-match",
    );

    await user.click(matches[2]);

    expect(audio.currentTime).toBe(5);
    expect(screen.getByText("3 / 3")).toBeVisible();
    expect(matches[2]).toHaveClass("transcript-match--selected");
  });

  it("keeps the transcript readable when search has no results", async () => {
    const user = userEvent.setup();
    render(<MeetingDetailPage meeting={meeting} onBack={vi.fn()} />);

    await user.type(
      screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }),
      "ngân sách",
    );

    expect(
      screen.getByText("Không tìm thấy kết quả. Thử từ hoặc cụm từ khác."),
    ).toBeVisible();
    expect(screen.getByText("Bắt đầu cuộc họp.")).toBeVisible();
  });

  it("pauses playback auto-scroll after search interaction", async () => {
    const user = userEvent.setup();
    const scrollIntoView = vi.fn();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
    Object.defineProperty(window, "matchMedia", {
      configurable: true,
      value: vi.fn().mockReturnValue({ matches: false }),
    });
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the stored meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 6,
    });

    screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }).focus();
    fireEvent.timeUpdate(audio);

    expect(
      screen.getByRole("button", { name: /Đi đến 00:05.0/ }),
    ).toHaveAttribute("aria-current", "true");
    expect(scrollIntoView).not.toHaveBeenCalled();

    await user.type(
      screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }),
      "kế hoạch quý",
    );
    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );
    expect(scrollIntoView).toHaveBeenCalledTimes(1);

    scrollIntoView.mockClear();
    audio.currentTime = 3;
    fireEvent.timeUpdate(audio);
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it("uses reduced-motion scrolling for search navigation", async () => {
    const user = userEvent.setup();
    const scrollIntoView = vi.fn();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
    Object.defineProperty(window, "matchMedia", {
      configurable: true,
      value: vi.fn().mockReturnValue({ matches: true }),
    });
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({ transcript: searchTranscript }),
    );
    render(<MeetingDetailPage meeting={meeting} onBack={vi.fn()} />);

    await user.type(
      screen.getByRole("searchbox", { name: "Tìm trong bản ghi" }),
      "kế hoạch quý",
    );
    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );

    expect(scrollIntoView).toHaveBeenLastCalledWith({
      block: "nearest",
      behavior: "auto",
    });
  });

  it("reports audio errors without removing the transcript", () => {
    const { container } = render(
      <MeetingDetailPage meeting={meeting} onBack={vi.fn()} />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the stored meeting audio player.");
    }

    fireEvent.error(audio);

    expect(screen.getByText("Không thể phát âm thanh.")).toBeVisible();
    expect(screen.getByText("Bắt đầu cuộc họp.")).toBeVisible();
  });

  it("returns to the dashboard with a clearly labelled action", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    render(<MeetingDetailPage meeting={meeting} onBack={onBack} />);

    await user.click(
      screen.getByRole("button", { name: "Quay lại cuộc họp" }),
    );

    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("renders the separated delete action and opens its confirmation dialog", async () => {
    const user = userEvent.setup();
    render(<MeetingDetailPage meeting={meeting} onBack={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "Xóa cuộc họp" }));

    expect(
      screen.getByRole("dialog", { name: "Xóa cuộc họp này?" }),
    ).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("button", { name: "Xuất bản ghi" })).toBeVisible();
  });

  it("keeps delete available for a failed meeting detail", () => {
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({
        transcript: null,
        error: "The transcript is unavailable because processing failed.",
      }),
    );
    render(
      <MeetingDetailPage
        meeting={{ ...meeting, status: "failed" }}
        onBack={vi.fn()}
      />,
    );

    expect(screen.getByText("Thất bại")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Xóa cuộc họp" }),
    ).toBeVisible();
  });

  it("offers a dashboard escape route when the meeting no longer exists", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    mockUseMeetingTranscript.mockReturnValue(
      transcriptState({
        transcript: null,
        error: "The meeting was not found.",
        isNotFound: true,
      }),
    );
    render(<MeetingDetailPage meeting={meeting} onBack={onBack} />);

    expect(
      screen.getByRole("heading", { name: "Không tìm thấy cuộc họp" }),
    ).toBeVisible();
    await user.click(
      screen.getByRole("button", { name: "Quay lại danh sách" }),
    );
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});
