import { useEffect, useRef } from "react";

import { Button, EmptyState, ErrorState } from "../../components/ui";
import type { MeetingSummary } from "../../types/api";
import { MeetingListSkeleton } from "./MeetingListSkeleton";
import { MeetingRow } from "./MeetingRow";

export interface MeetingHistoryProps {
  meetings: MeetingSummary[];
  isLoading: boolean;
  error: string | null;
  onRetry: () => void;
  onUpload: () => void;
  onOpenMeeting: (meeting: MeetingSummary) => void;
  onRetryAccepted: (meetingId: string, jobId: string) => void;
  onRetryMissing: (meetingId: string) => void;
  onDeleted: (meetingId: string, wasAlreadyDeleted: boolean) => void;
  onArchived?: (meetingId: string, archivedAt: string) => void;
  onRestored?: (meetingId: string) => void;
  onClearFilters?: () => void;
  activeQuery?: string;
  emptyTitle?: string;
  emptyDescription?: string;
  totalCount?: number;
  showUploadAction?: boolean;
  timeMode?: "updated" | "created";
  selection?: {
    selectedIds: ReadonlySet<string>;
    onMeetingChange: (meetingId: string, selected: boolean) => void;
    onVisibleChange: (meetingIds: string[], selected: boolean) => void;
  };
}

interface SelectAllCheckboxProps {
  checked: boolean;
  indeterminate: boolean;
  disabled: boolean;
  onChange: (selected: boolean) => void;
}

function SelectAllCheckbox({
  checked,
  indeterminate,
  disabled,
  onChange,
}: SelectAllCheckboxProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (inputRef.current) inputRef.current.indeterminate = indeterminate;
  }, [indeterminate]);

  return (
    <input
      ref={inputRef}
      className="meeting-selection-checkbox"
      type="checkbox"
      checked={checked}
      disabled={disabled}
      aria-label="Chọn tất cả bản ghi có thể thao tác trên trang này"
      onChange={(event) => onChange(event.target.checked)}
    />
  );
}

export function MeetingHistory({
  meetings,
  isLoading,
  error,
  onRetry,
  onUpload,
  onOpenMeeting,
  onRetryAccepted,
  onRetryMissing,
  onDeleted,
  onArchived = () => undefined,
  onRestored = () => undefined,
  onClearFilters,
  activeQuery = "",
  emptyTitle = "Chưa có cuộc họp nào",
  emptyDescription = "Tải lên một tệp âm thanh để tạo bản ghi đầu tiên.",
  totalCount,
  showUploadAction = true,
  timeMode = "updated",
  selection,
}: MeetingHistoryProps) {
  const selectableMeetingIds = meetings
    .filter(
      (meeting) =>
        meeting.status === "completed" || meeting.status === "failed",
    )
    .map((meeting) => meeting.id);
  const selectedVisibleCount = selection
    ? selectableMeetingIds.filter((meetingId) =>
        selection.selectedIds.has(meetingId),
      ).length
    : 0;
  const areAllVisibleSelected =
    selectableMeetingIds.length > 0 &&
    selectedVisibleCount === selectableMeetingIds.length;
  let content;

  if (isLoading && meetings.length === 0) {
    content = <MeetingListSkeleton />;
  } else if (error) {
    content = (
      <ErrorState
        className="meeting-history__state"
        title="Không thể tải lịch sử cuộc họp"
        message={error}
        onRetry={onRetry}
      />
    );
  } else if (meetings.length === 0) {
    const isFilteredEmpty = Boolean(onClearFilters);
    content = (
      <EmptyState
        className="meeting-history__state"
        title={emptyTitle}
        description={emptyDescription}
        action={
          isFilteredEmpty ? (
            <Button variant="secondary" onClick={onClearFilters}>Xóa tìm kiếm và bộ lọc</Button>
          ) : showUploadAction ? (
            <Button onClick={onUpload}>Tải âm thanh đầu tiên</Button>
          ) : undefined
        }
      />
    );
  } else {
    content = (
      <div className="meeting-table-wrap" aria-busy={isLoading}>
        <table className="meeting-table">
          <caption className="visually-hidden">
            Lịch sử các cuộc họp đã tải lên VietMeet
          </caption>
          <thead>
            <tr>
              {selection ? (
                <th className="meeting-table__selection" scope="col">
                  <SelectAllCheckbox
                    checked={areAllVisibleSelected}
                    indeterminate={
                      selectedVisibleCount > 0 && !areAllVisibleSelected
                    }
                    disabled={selectableMeetingIds.length === 0}
                    onChange={(selected) =>
                      selection.onVisibleChange(selectableMeetingIds, selected)
                    }
                  />
                </th>
              ) : null}
              <th scope="col">Cuộc họp</th>
              <th scope="col">Trạng thái</th>
              <th scope="col">Thời lượng</th>
              <th scope="col">{timeMode === "created" ? "Bắt đầu" : "Cập nhật"}</th>
              <th scope="col">Đoạn hội thoại</th>
              <th scope="col"><span className="visually-hidden">Thao tác</span></th>
            </tr>
          </thead>
          <tbody>
            {meetings.map((meeting) => (
              <MeetingRow
                key={meeting.id}
                meeting={meeting}
                onOpenMeeting={onOpenMeeting}
                onRetryAccepted={onRetryAccepted}
                onRetryMissing={onRetryMissing}
                onDeleted={onDeleted}
                onArchived={onArchived}
                onRestored={onRestored}
                selection={
                  selection
                    ? {
                        isSelected: selection.selectedIds.has(meeting.id),
                        isSelectable:
                          meeting.status === "completed" ||
                          meeting.status === "failed",
                        onChange: (selected) =>
                          selection.onMeetingChange(meeting.id, selected),
                      }
                    : undefined
                }
                timeMode={timeMode}
              />
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <section className="meeting-history" aria-labelledby="meeting-history-title">
      <div className="meeting-history__header">
        <div>
          <h2 id="meeting-history-title">Danh sách cuộc họp</h2>
          <p>
            Theo dõi transcript và trạng thái xử lý AI từ audio đã tải lên.
          </p>
        </div>
        {meetings.length > 0 ? (
          <span className="meeting-history__count">
          {totalCount ?? meetings.length} cuộc họp
          </span>
        ) : null}
      </div>
      {meetings.length === 0 && activeQuery ? (
        <p className="meeting-history__query" aria-live="polite">
          Không có kết quả cho “{activeQuery}”.
        </p>
      ) : null}
      {content}
    </section>
  );
}
