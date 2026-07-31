import type { MeetingStatus } from "../../types/api";

const stageLabels: Record<string, string> = {
  uploaded: "Đã nhận tệp",
  queued: "Đang chờ bộ xử lý",
  validating: "Đang kiểm tra âm thanh",
  audio_validation: "Đang kiểm tra âm thanh",
  normalizing: "Đang chuẩn hóa âm thanh",
  audio_preprocessing: "Đang chuẩn hóa âm thanh",
  audio_preprocessed: "Đã chuẩn hóa âm thanh",
  transcribing: "Đang nhận dạng giọng nói",
  speech_to_text: "Đang nhận dạng giọng nói",
  merging: "Đang ghép các phân đoạn",
  transcript_merge: "Đang ghép các phân đoạn",
  transcript_persistence: "Đang lưu bản ghi",
  transcript_completed: "Đã hoàn tất bản ghi",
  no_speech: "Không phát hiện lời nói",
};

export function meetingTitle(
  title: string | null,
  originalFilename: string,
): string {
  const normalizedTitle = title?.trim();
  return normalizedTitle ? normalizedTitle : originalFilename;
}

export function formatMeetingStage(
  stage: string | null,
  status: MeetingStatus,
): string {
  const normalizedStage = stage?.trim().toLowerCase();
  if (normalizedStage && stageLabels[normalizedStage]) {
    return stageLabels[normalizedStage];
  }

  if (status === "pending") {
    return "Đang chờ xử lý";
  }
  if (status === "processing") {
    return "Đang xử lý âm thanh";
  }
  if (status === "completed") {
    return "Đã hoàn tất";
  }
  return "Không thể hoàn tất";
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds <= 0) {
    return "Chưa xác định";
  }

  const totalSeconds = Math.round(seconds);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainingSeconds = totalSeconds % 60;

  if (hours > 0) {
    return minutes > 0 ? `${hours} giờ ${minutes} phút` : `${hours} giờ`;
  }
  if (minutes > 0) {
    return remainingSeconds > 0
      ? `${minutes} phút ${remainingSeconds} giây`
      : `${minutes} phút`;
  }
  return `${remainingSeconds} giây`;
}

const updatedAtFormatter = new Intl.DateTimeFormat("vi-VN", {
  dateStyle: "medium",
  timeStyle: "short",
});

export function formatUpdatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "Không rõ thời gian";
  }
  return updatedAtFormatter.format(date);
}

export function formatSegmentCount(count: number): string {
  return `${new Intl.NumberFormat("vi-VN").format(count)} phân đoạn`;
}

