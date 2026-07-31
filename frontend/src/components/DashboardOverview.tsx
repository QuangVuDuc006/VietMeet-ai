import { Button, Progress } from "./ui";
import {
  formatMeetingStage,
  meetingTitle,
} from "../features/meetings/meetingFormatters";
import type { MeetingSummary } from "../types/api";

export interface DashboardOverviewProps {
  meetings: MeetingSummary[];
  isLoading: boolean;
}

function RecordingsIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M7 5.5h10v13H7zM4 8.5v10a2 2 0 0 0 2 2h8M10 9h4M10 12h4M10 15h2" />
    </svg>
  );
}

function ProcessingIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v5h-5" />
    </svg>
  );
}

function CompletedIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="8" />
      <path d="m8.5 12 2.25 2.25L15.75 9" />
    </svg>
  );
}

function DurationIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="8" />
      <path d="M12 7v5l3 2" />
    </svg>
  );
}

function compactDuration(totalSeconds: number): string {
  if (totalSeconds <= 0) {
    return "0 phút";
  }
  const totalMinutes = Math.round(totalSeconds / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) {
    return `${Math.max(minutes, 1)} phút`;
  }
  return minutes === 0 ? `${hours} giờ` : `${hours}g ${minutes}p`;
}

export function DashboardOverview({
  meetings,
  isLoading,
}: DashboardOverviewProps) {
  const processing = meetings.filter(
    (meeting) =>
      meeting.status === "pending" || meeting.status === "processing",
  ).length;
  const completed = meetings.filter(
    (meeting) => meeting.status === "completed",
  ).length;
  const knownDuration = meetings.reduce(
    (total, meeting) => total + (meeting.duration_seconds ?? 0),
    0,
  );
  const display = (value: string | number) =>
    isLoading && meetings.length === 0 ? "—" : value;

  const stats = [
    {
      label: "Tổng bản ghi",
      value: display(meetings.length),
      helper: "Dữ liệu từ workspace",
      icon: <RecordingsIcon />,
      tone: "primary",
    },
    {
      label: "Đang xử lý",
      value: display(processing),
      helper: processing > 0 ? "Đang tự động cập nhật" : "Không có công việc chờ",
      icon: <ProcessingIcon />,
      tone: "tertiary",
    },
    {
      label: "Đã hoàn tất",
      value: display(completed),
      helper: completed > 0 ? "Sẵn sàng nghe và xuất" : "Chưa có transcript hoàn tất",
      icon: <CompletedIcon />,
      tone: "secondary",
    },
    {
      label: "Tổng thời lượng",
      value: display(compactDuration(knownDuration)),
      helper: "Theo metadata sẵn có",
      icon: <DurationIcon />,
      tone: "neutral",
    },
  ];

  return (
    <section
      className="dashboard-stats"
      aria-label="Tổng quan cuộc họp"
      aria-busy={isLoading}
    >
      {stats.map((stat) => (
        <article
          className={`dashboard-stat dashboard-stat--${stat.tone}`}
          key={stat.label}
        >
          <span className="dashboard-stat__icon">{stat.icon}</span>
          <div>
            <p>{stat.label}</p>
            <strong>{stat.value}</strong>
            <small>{stat.helper}</small>
          </div>
        </article>
      ))}
    </section>
  );
}

export function ProcessingQueue({
  meetings,
  onViewAll,
  limit = 4,
}: {
  meetings: MeetingSummary[];
  onViewAll?: () => void;
  limit?: number;
}) {
  const activeMeetings = meetings.filter(
    (meeting) =>
      meeting.status === "pending" || meeting.status === "processing",
  );

  return (
    <section className="dashboard-queue" aria-labelledby="processing-queue-title">
      <div className="dashboard-queue__header">
        <div>
          <p className="eyebrow">Trạng thái trực tiếp</p>
          <h2 id="processing-queue-title">Hàng đợi xử lý</h2>
        </div>
        <div className="dashboard-queue__header-actions">
          <span aria-label={`${activeMeetings.length} công việc đang hoạt động`}>
            {activeMeetings.length}
          </span>
          {onViewAll ? <Button variant="ghost" onClick={onViewAll}>Xem hàng đợi</Button> : null}
        </div>
      </div>

      {activeMeetings.length === 0 ? (
        <div className="dashboard-queue__empty" role="status">
          <CompletedIcon />
          <div>
            <strong>Hàng đợi đang trống</strong>
            <p>Công việc mới sẽ xuất hiện ở đây sau khi tải audio lên.</p>
          </div>
        </div>
      ) : (
        <ol className="dashboard-queue__list">
          {activeMeetings.slice(0, limit).map((meeting) => (
            <li key={meeting.id}>
              <div className="dashboard-queue__item-heading">
                <strong>{meetingTitle(meeting.title, meeting.original_filename)}</strong>
                <span>{meeting.progress ?? 0}%</span>
              </div>
              <Progress
                value={meeting.progress ?? 0}
                label={`Tiến độ ${meetingTitle(meeting.title, meeting.original_filename)}`}
              />
              <small>
                {formatMeetingStage(meeting.current_stage, meeting.status)}
              </small>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
