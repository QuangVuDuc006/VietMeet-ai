import { useEffect, useMemo, useState } from "react";

import { getMeetingAudioUrl } from "../api/client";
import { Button, ErrorState } from "../components/ui";
import { DeleteMeetingDialog } from "../features/meetings/DeleteMeetingDialog";
import { MeetingDetailHeader } from "../features/meetings/MeetingDetailHeader";
import { RetryMeetingAction } from "../features/meetings/RetryMeetingAction";
import { StoredTranscriptSkeleton } from "../features/transcript/StoredTranscriptSkeleton";
import { TranscriptExportAction } from "../features/transcript/TranscriptExportAction";
import { TranscriptPlayback } from "../features/transcript/TranscriptPlayback";
import { useMeetingTranscript } from "../hooks/useMeetingTranscript";
import { useUpdateTranscriptSegment } from "../hooks/useUpdateTranscriptSegment";
import type { MeetingSummary } from "../types/api";
import {
  formatDuration,
  formatSegmentCount,
  formatUpdatedAt,
} from "../features/meetings/meetingFormatters";

function SparklesIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="M12 3.5c.7 3.2 2.3 4.8 5.5 5.5-3.2.7-4.8 2.3-5.5 5.5-.7-3.2-2.3-4.8-5.5-5.5 3.2-.7 4.8-2.3 5.5-5.5Z" />
      <path d="M18.5 14.5c.35 1.65 1.35 2.65 3 3-1.65.35-2.65 1.35-3 3-.35-1.65-1.35-2.65-3-3 1.65-.35 2.65-1.35 3-3ZM5 14c.3 1.35 1.15 2.2 2.5 2.5C6.15 16.8 5.3 17.65 5 19c-.3-1.35-1.15-2.2-2.5-2.5C3.85 16.2 4.7 15.35 5 14Z" />
    </svg>
  );
}

export interface MeetingDetailPageProps {
  meeting: MeetingSummary;
  onBack: () => void;
  onDeleted?: (meetingId: string, wasAlreadyDeleted: boolean) => void;
  onRetryAccepted?: (meetingId: string, jobId: string) => void;
  onRetryMissing?: (meetingId: string) => void;
}

export function MeetingDetailPage({
  meeting,
  onBack,
  onDeleted,
  onRetryAccepted,
  onRetryMissing,
}: MeetingDetailPageProps) {
  const {
    transcript,
    isLoading,
    error,
    isNotFound,
    refetch,
    applySegmentUpdate,
  } =
    useMeetingTranscript(meeting.id);
  const { saveSegment } = useUpdateTranscriptSegment(
    meeting.id,
    applySegmentUpdate,
  );
  const [audioError, setAudioError] = useState(false);
  const isFailed = meeting.status === "failed";
  const audioUrl = useMemo(
    () => getMeetingAudioUrl(meeting.id),
    [meeting.id],
  );

  useEffect(() => {
    setAudioError(false);
  }, [meeting.id]);

  return (
    <div className="meeting-detail-page">
      <MeetingDetailHeader
        meeting={meeting}
        onBack={onBack}
        actions={
          <TranscriptExportAction
            meetingId={meeting.id}
            isAvailable={
              meeting.status === "completed" &&
              Boolean(transcript && transcript.segments.length > 0)
            }
          />
        }
      />

      <div className="meeting-detail-body">
        <aside className="meeting-detail-nav" aria-label="Điều hướng chi tiết cuộc họp">
          <strong>Điều hướng</strong>
          <a href="#stored-transcript-title" aria-current="page">Transcript</a>
          <a href="#meeting-audio">Bản ghi âm</a>
          <a href="#meeting-summary">AI Summary</a>

          <section className="meeting-detail-sidebar-card" aria-labelledby="meeting-details-title">
            <h2 id="meeting-details-title">Chi tiết</h2>
            <dl>
              <div>
                <dt>Ngày tạo</dt>
                <dd>{formatUpdatedAt(meeting.created_at)}</dd>
              </div>
              <div>
                <dt>Thời lượng</dt>
                <dd>{formatDuration(meeting.duration_seconds)}</dd>
              </div>
              <div>
                <dt>Nội dung</dt>
                <dd>{formatSegmentCount(meeting.segment_count)}</dd>
              </div>
              <div>
                <dt>Người tham gia</dt>
                <dd title="Backend chưa cung cấp danh sách người tham gia">Chưa xác định</dd>
              </div>
            </dl>
          </section>

          <button type="button" className="meeting-detail-nav__delete" aria-label="Đi đến khu vực xóa cuộc họp" onClick={() => {
            document.querySelector<HTMLElement>(".meeting-delete-action")?.focus();
            document.querySelector<HTMLElement>(".meeting-danger-zone")?.scrollIntoView({ block: "center" });
          }}>Xóa cuộc họp</button>
        </aside>

        <div className="meeting-detail-content">

      <section
        className="meeting-detail-workspace"
        aria-labelledby="stored-transcript-title"
      >
        <div className="meeting-detail-workspace__header">
          <div>
            <p className="eyebrow">Nội dung cuộc họp</p>
            <h2 id="stored-transcript-title">Transcript</h2>
          </div>
          <div className="meeting-detail-workspace__header-actions">
            {transcript ? (
              <dl className="transcript-meta">
                <div>
                  <dt>Ngôn ngữ</dt>
                  <dd>{transcript.language}</dd>
                </div>
                <div>
                  <dt>Mô hình</dt>
                  <dd>{transcript.model}</dd>
                </div>
              </dl>
            ) : null}
          </div>
        </div>

        {audioError ? (
          <div className="meeting-audio-error" role="alert">
            <strong>Không thể phát âm thanh.</strong>
            <span>
              Kiểm tra tệp đã lưu hoặc kết nối tới máy chủ. Bản ghi bên dưới
              vẫn có thể đọc được.
            </span>
          </div>
        ) : null}

        <TranscriptPlayback
          audioUrl={audioUrl}
          fileName={meeting.original_filename}
          durationSeconds={meeting.duration_seconds}
          transcript={transcript}
          enableSearch
          onUpdateSegment={saveSegment}
          onAudioError={() => setAudioError(true)}
          onAudioReady={() => setAudioError(false)}
        />

        {isLoading && !transcript ? <StoredTranscriptSkeleton /> : null}

        {isFailed ? (
          <div className="meeting-detail-failed-state">
            <strong>Xử lý chưa hoàn tất.</strong>
            <span>
              {meeting.error_message?.trim() ||
                "Không thể tạo bản ghi cho cuộc họp này."}
            </span>
          </div>
        ) : null}

        {error && !isNotFound && !isFailed ? (
          <ErrorState
            className="meeting-detail-state"
            title="Chưa thể tải bản ghi"
            message={error}
            onRetry={() => void refetch()}
          />
        ) : null}

        {error && isNotFound ? (
          <ErrorState
            className="meeting-detail-state"
            title="Không tìm thấy cuộc họp"
            message="Cuộc họp này không còn tồn tại hoặc dữ liệu đã được di chuyển."
            action={
              <Button variant="secondary" onClick={onBack}>
                Quay lại danh sách
              </Button>
            }
          />
        ) : null}
      </section>

      {isFailed ? (
        <section
          className="meeting-recovery-zone"
          aria-labelledby={`meeting-retry-title-${meeting.id}`}
        >
          <div>
            <p className="eyebrow">Khôi phục xử lý</p>
            <h2 id={`meeting-retry-title-${meeting.id}`}>
              Thử lại từ audio gốc
            </h2>
            <p>
              VietMeet sẽ dọn dữ liệu xử lý dở và đưa cuộc họp trở lại hàng
              đợi. Audio gốc vẫn được giữ nguyên.
            </p>
          </div>
          <RetryMeetingAction
            meetingId={meeting.id}
            onAccepted={(meetingId, jobId) => {
              if (onRetryAccepted) {
                onRetryAccepted(meetingId, jobId);
              } else {
                onBack();
              }
            }}
            onMissing={(meetingId) => {
              if (onRetryMissing) {
                onRetryMissing(meetingId);
              } else {
                onBack();
              }
            }}
          />
        </section>
      ) : null}

      <DeleteMeetingDialog
        meetingId={meeting.id}
        onDeleted={(meetingId, wasAlreadyDeleted) => {
          if (onDeleted) {
            onDeleted(meetingId, wasAlreadyDeleted);
          } else {
            onBack();
          }
        }}
      />
        </div>

        <aside className="meeting-detail-insights" aria-labelledby="ai-insights-title">
          <div className="meeting-detail-insights__heading">
            <SparklesIcon />
            <h2 id="ai-insights-title">AI Insights</h2>
          </div>
          <article id="meeting-summary" className="meeting-summary-coming-soon">
            <p className="eyebrow">AI Summary</p>
            <strong>Coming soon</strong>
            <p>Tính năng tóm tắt cuộc họp bằng AI đang được phát triển.</p>
          </article>
        </aside>
      </div>

    </div>
  );
}
