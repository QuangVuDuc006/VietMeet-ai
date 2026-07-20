import type { JobStatusResponse } from "../types/api";

const stageLabels: Record<string, string> = {
  queued: "Đang chờ bộ xử lý",
  audio_preprocessing: "Đang chuẩn hóa âm thanh",
  audio_preprocessed: "Đã chuẩn hóa âm thanh",
  speech_to_text: "Đang nhận dạng giọng nói",
  transcript_merge: "Đang ghép các phân đoạn",
  transcript_persistence: "Đang lưu bản ghi",
  transcript_completed: "Đã hoàn tất bản ghi",
  no_speech: "Không phát hiện lời nói",
};

export function stageLabel(stage: string): string {
  return stageLabels[stage] ?? `Máy chủ đang xử lý: ${stage}`;
}

interface JobProgressProps {
  job: JobStatusResponse | null;
  uploadProgress: number;
  isUploading: boolean;
  connectionMessage: string | null;
}

export function JobProgress({
  job,
  uploadProgress,
  isUploading,
  connectionMessage,
}: JobProgressProps) {
  const progress = isUploading ? uploadProgress : (job?.progress ?? 0);
  const label = isUploading
    ? "Đang tải âm thanh lên"
    : job
      ? stageLabel(job.stage)
      : "Đang khởi tạo";

  return (
    <section className="progress-panel" aria-labelledby="progress-title">
      <div className="progress-panel__header">
        <div>
          <p className="eyebrow">Trạng thái thực</p>
          <h2 id="progress-title">{label}</h2>
        </div>
        <strong className="progress-value">{Math.round(progress)}%</strong>
      </div>

      <progress
        className="progress-track"
        aria-label={label}
        max={100}
        value={Math.max(0, Math.min(100, progress))}
      >
        {Math.round(progress)}%
      </progress>

      <div className="job-metadata" aria-live="polite">
        <span>
          {isUploading
            ? "Đang chuyển dữ liệu"
            : job?.status === "pending"
              ? "Đang chờ"
              : "Đang chạy"}
        </span>
        {job ? <span>Mã công việc {job.job_id}</span> : null}
      </div>

      {connectionMessage ? (
        <p className="connection-note" role="status">
          {connectionMessage}
        </p>
      ) : null}
    </section>
  );
}
