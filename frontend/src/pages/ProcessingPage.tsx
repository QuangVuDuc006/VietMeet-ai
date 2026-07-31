import { useMemo, useState } from "react";

import { navigate } from "../app/navigation";
import { UploadQueuePanel } from "../components/UploadQueuePanel";
import { Button, EmptyState, Toast } from "../components/ui";
import { MeetingHistory } from "../features/meetings/MeetingHistory";
import type { UploadQueueItem } from "../hooks/useUploadQueue";
import type { MeetingSummary } from "../types/api";
import type { MeetingPageActions } from "./meetingPageTypes";

type ProcessingFilter =
  | "all"
  | "waiting"
  | "uploading"
  | "processing"
  | "failed";

const FILTERS: Array<{ value: ProcessingFilter; label: string }> = [
  { value: "all", label: "Tất cả" },
  { value: "waiting", label: "Đang chờ" },
  { value: "uploading", label: "Đang tải lên" },
  { value: "processing", label: "Đang xử lý" },
  { value: "failed", label: "Thất bại" },
];

export interface ProcessingPageProps extends MeetingPageActions {
  meetings: MeetingSummary[];
  uploadItems: UploadQueueItem[];
  isLoading: boolean;
  error: string | null;
  onRetryLoad: () => void;
  onCancelUpload: (id: string) => void;
  onRetryUpload: (id: string) => void;
  onRemoveUpload: (id: string) => void;
  notice?: string | null;
  onDismissNotice?: () => void;
}

export function ProcessingPage({
  meetings,
  uploadItems,
  isLoading,
  error,
  onRetryLoad,
  onCancelUpload,
  onRetryUpload,
  onRemoveUpload,
  notice,
  onDismissNotice,
  ...actions
}: ProcessingPageProps) {
  const [filter, setFilter] = useState<ProcessingFilter>("all");
  const activeBackend = useMemo(
    () =>
      meetings.filter(
        (meeting) =>
          !meeting.archived_at &&
          ["pending", "processing", "failed"].includes(meeting.status),
      ),
    [meetings],
  );
  const relevantUploads = uploadItems.filter(
    (item) =>
      item.status !== "cancelled" &&
      (!item.meetingId ||
        !activeBackend.some((meeting) => meeting.id === item.meetingId)),
  );
  const counts: Record<ProcessingFilter, number> = {
    all: relevantUploads.length + activeBackend.length,
    waiting:
      relevantUploads.filter(
        (item) => item.status === "waiting" || item.status === "queued",
      ).length +
      activeBackend.filter((meeting) => meeting.status === "pending").length,
    uploading: relevantUploads.filter((item) => item.status === "uploading")
      .length,
    processing: activeBackend.filter(
      (meeting) => meeting.status === "processing",
    ).length,
    failed:
      relevantUploads.filter((item) => item.status === "failed").length +
      activeBackend.filter((meeting) => meeting.status === "failed").length,
  };
  const visibleUploads = relevantUploads.filter((item) => {
    if (filter === "all") return true;
    if (filter === "waiting")
      return item.status === "waiting" || item.status === "queued";
    return item.status === filter;
  });
  const visibleMeetings = activeBackend.filter((meeting) => {
    if (filter === "all") return true;
    if (filter === "waiting") return meeting.status === "pending";
    return meeting.status === filter;
  });
  const hasResults = visibleUploads.length > 0 || visibleMeetings.length > 0;

  return (
    <div className="dashboard-page processing-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Trạng thái theo thời gian thực</p>
          <h1 tabIndex={-1}>Đang xử lý</h1>
          <p>Theo dõi từng bước từ tải lên, chờ worker đến tạo transcript.</p>
        </div>
        <Button onClick={() => navigate("/recordings/new")}>
          Tạo bản ghi mới
        </Button>
      </header>
      <Toast
        message={notice ?? null}
        onDismiss={onDismissNotice ?? (() => undefined)}
      />

      <div
        className="processing-filter-tabs"
        role="group"
        aria-label="Lọc hàng đợi theo trạng thái"
      >
        {FILTERS.map((item) => (
          <button
            key={item.value}
            type="button"
            aria-pressed={filter === item.value}
            onClick={() => setFilter(item.value)}
          >
            <span>{item.label}</span>
            <small>{counts[item.value]}</small>
          </button>
        ))}
      </div>

      {!hasResults && !isLoading && !error ? (
        <EmptyState
          className="processing-empty-state"
          title={
            filter === "all"
              ? "Hàng đợi đang trống"
              : `Không có mục “${FILTERS.find((item) => item.value === filter)?.label}”`
          }
          description="Bản ghi mới sẽ xuất hiện tại đây ngay khi bạn bắt đầu tải audio."
          action={
            <Button onClick={() => navigate("/recordings/new")}>
              Tạo bản ghi mới
            </Button>
          }
        />
      ) : null}

      {visibleUploads.length > 0 ? (
        <UploadQueuePanel
          items={visibleUploads}
          onCancel={onCancelUpload}
          onRetry={onRetryUpload}
          onRemove={onRemoveUpload}
          onOpenProcessing={() => undefined}
        />
      ) : null}

      {visibleMeetings.length > 0 || isLoading || error ? (
        <MeetingHistory
          meetings={visibleMeetings}
          isLoading={isLoading}
          error={error}
          onRetry={onRetryLoad}
          onUpload={() => navigate("/recordings/new")}
          onOpenMeeting={actions.onOpenMeeting}
          onRetryAccepted={actions.onRetryAccepted}
          onRetryMissing={actions.onRetryMissing}
          onDeleted={actions.onDeleted}
          onArchived={actions.onArchived}
          onRestored={actions.onRestored}
          emptyTitle="Không có bản ghi ở trạng thái này"
          emptyDescription="Chọn trạng thái khác hoặc tạo một bản ghi mới."
          timeMode="created"
        />
      ) : null}
    </div>
  );
}
