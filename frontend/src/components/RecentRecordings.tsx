import { navigate } from "../app/navigation";
import {
  formatDuration,
  formatUpdatedAt,
  meetingTitle,
} from "../features/meetings/meetingFormatters";
import type { MeetingSummary } from "../types/api";
import { Button, EmptyState, Skeleton, StatusBadge } from "./ui";

export interface RecentRecordingsProps {
  meetings: MeetingSummary[];
  isLoading: boolean;
  onOpenMeeting: (meeting: MeetingSummary) => void;
  limit?: number;
}

export function RecentRecordings({
  meetings,
  isLoading,
  onOpenMeeting,
  limit = 5,
}: RecentRecordingsProps) {
  const recent = [...meetings]
    .sort(
      (left, right) =>
        Date.parse(right.created_at) - Date.parse(left.created_at),
    )
    .slice(0, limit);

  return (
    <section
      className="recent-recordings"
      aria-labelledby="recent-recordings-title"
    >
      <div className="section-title-row">
        <div>
          <p className="eyebrow">Hoạt động gần đây</p>
          <h2 id="recent-recordings-title">Bản ghi gần đây</h2>
        </div>
        <Button variant="ghost" onClick={() => navigate("/recordings")}>
          Xem tất cả bản ghi
        </Button>
      </div>
      {isLoading && recent.length === 0 ? (
        <div
          className="recent-recordings__skeleton"
          aria-label="Đang tải bản ghi gần đây"
        >
          {Array.from({ length: 3 }, (_, index) => (
            <Skeleton key={index} height="64px" />
          ))}
        </div>
      ) : recent.length === 0 ? (
        <EmptyState
          title="Chưa có bản ghi"
          description="Tạo bản ghi đầu tiên để bắt đầu xây dựng lịch sử cuộc họp."
          action={
            <Button onClick={() => navigate("/recordings/new")}>
              Tạo bản ghi mới
            </Button>
          }
        />
      ) : (
        <ol className="recent-recordings__list">
          {recent.map((meeting) => {
            const canOpen =
              meeting.status === "completed" || meeting.status === "failed";
            const content = (
              <>
                <span className="recent-recordings__identity">
                  <strong>
                    {meetingTitle(meeting.title, meeting.original_filename)}
                  </strong>
                  <small>
                    {formatDuration(meeting.duration_seconds)} ·{" "}
                    {formatUpdatedAt(meeting.updated_at)}
                  </small>
                </span>
                <StatusBadge status={meeting.status} />
                {canOpen ? (
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="m9 6 6 6-6 6" />
                  </svg>
                ) : null}
              </>
            );
            return (
              <li key={meeting.id}>
                {canOpen ? (
                  <button
                    type="button"
                    onClick={() => onOpenMeeting(meeting)}
                    aria-label={`Mở chi tiết ${meetingTitle(meeting.title, meeting.original_filename)}`}
                  >
                    {content}
                  </button>
                ) : (
                  <div>{content}</div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
