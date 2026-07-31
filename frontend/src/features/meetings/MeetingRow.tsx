import { Progress, StatusBadge } from "../../components/ui";
import type { MeetingSummary } from "../../types/api";
import {
  formatDuration,
  formatMeetingStage,
  formatSegmentCount,
  formatUpdatedAt,
  meetingTitle,
} from "./meetingFormatters";
import { RetryMeetingAction } from "./RetryMeetingAction";
import { MeetingActionsMenu } from "./MeetingActionsMenu";

export interface MeetingRowProps {
  meeting: MeetingSummary;
  onOpenMeeting: (meeting: MeetingSummary) => void;
  onRetryAccepted: (meetingId: string, jobId: string) => void;
  onRetryMissing: (meetingId: string) => void;
  onDeleted: (meetingId: string, wasAlreadyDeleted: boolean) => void;
  onArchived: (meetingId: string, archivedAt: string) => void;
  onRestored: (meetingId: string) => void;
  selection?: {
    isSelected: boolean;
    isSelectable: boolean;
    onChange: (selected: boolean) => void;
  };
  timeMode?: "updated" | "created";
}

export function MeetingRow({
  meeting,
  onOpenMeeting,
  onRetryAccepted,
  onRetryMissing,
  onDeleted,
  onArchived,
  onRestored,
  selection,
  timeMode = "updated",
}: MeetingRowProps) {
  const title = meetingTitle(meeting.title, meeting.original_filename);
  const isInProgress =
    meeting.status === "pending" || meeting.status === "processing";
  const canOpenDetail =
    meeting.status === "completed" || meeting.status === "failed";

  return (
    <tr
      className={[
        "meeting-row",
        canOpenDetail ? "meeting-row--openable" : "",
        selection?.isSelected ? "meeting-row--selected" : "",
      ].filter(Boolean).join(" ")}
    >
      {selection ? (
        <td className="meeting-cell meeting-cell--selection" data-label="Chọn">
          <label className="meeting-selection-control">
            <input
              className="meeting-selection-checkbox"
              type="checkbox"
              checked={selection.isSelected}
              disabled={!selection.isSelectable}
              aria-label={
                selection.isSelectable
                  ? `Chọn bản ghi ${title}`
                  : `Không thể chọn ${title} khi bản ghi đang xử lý`
              }
              title={
                selection.isSelectable
                  ? undefined
                  : "Chỉ có thể lưu trữ hoặc xóa bản ghi đã hoàn tất hoặc thất bại."
              }
              onChange={(event) => selection.onChange(event.target.checked)}
            />
          </label>
        </td>
      ) : null}
      <td className="meeting-cell meeting-cell--identity" data-label="Cuộc họp">
        {canOpenDetail ? (
          <button
            className="meeting-row__primary"
            type="button"
            aria-label={`Mở chi tiết ${title}`}
            data-meeting-open={meeting.id}
            onClick={() => onOpenMeeting(meeting)}
          >
            <span className="meeting-row__identity-copy">
              <strong>{title}</strong>
              <span className="meeting-row__filename" title={meeting.original_filename}>
                {meeting.title?.trim() ? meeting.original_filename : "Tên lấy từ tệp gốc"}
              </span>
            </span>
            <svg className="meeting-row__chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg>
          </button>
        ) : (
          <div className="meeting-row__primary meeting-row__primary--static">
            <span className="meeting-row__identity-copy">
              <strong>{title}</strong>
              <span className="meeting-row__filename" title={meeting.original_filename}>
                {meeting.title?.trim() ? meeting.original_filename : "Tên lấy từ tệp gốc"}
              </span>
            </span>
          </div>
        )}
      </td>
      <td className="meeting-cell meeting-cell--status" data-label="Trạng thái">
        <div
          className="meeting-status"
          data-meeting-retry-status={meeting.id}
          tabIndex={-1}
        >
          <StatusBadge status={meeting.status} />
          {isInProgress ? (
            <>
              <span className="meeting-status__stage">
                {formatMeetingStage(meeting.current_stage, meeting.status)}
              </span>
              <Progress
                value={meeting.progress ?? 0}
                label={`Tiến độ xử lý ${title}`}
                showValue
              />
            </>
          ) : null}
          {meeting.status === "failed" ? (
            <>
              <p className="meeting-status__error">
                {meeting.error_message?.trim() ||
                  "Không thể xử lý cuộc họp này."}
              </p>
              <RetryMeetingAction
                meetingId={meeting.id}
                onAccepted={onRetryAccepted}
                onMissing={onRetryMissing}
              />
            </>
          ) : null}
        </div>
      </td>
      <td className="meeting-cell" data-label="Thời lượng">
        {formatDuration(meeting.duration_seconds)}
      </td>
      <td className="meeting-cell" data-label={timeMode === "created" ? "Bắt đầu" : "Cập nhật"}>
        <time dateTime={timeMode === "created" ? meeting.created_at : meeting.updated_at}>
          {formatUpdatedAt(timeMode === "created" ? meeting.created_at : meeting.updated_at)}
        </time>
      </td>
      <td className="meeting-cell" data-label="Đoạn hội thoại">
        {meeting.status === "completed"
          ? formatSegmentCount(meeting.segment_count)
          : "—"}
      </td>
      <td className="meeting-cell meeting-cell--actions" data-label="Thao tác">
        <MeetingActionsMenu
          meeting={meeting}
          onOpenMeeting={onOpenMeeting}
          onDeleted={onDeleted}
          onRetryAccepted={onRetryAccepted}
          onRetryMissing={onRetryMissing}
          onArchived={onArchived}
          onRestored={onRestored}
        />
      </td>
    </tr>
  );
}
