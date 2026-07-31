import { useEffect } from "react";

import { navigate } from "../app/navigation";
import {
  DashboardOverview,
  ProcessingQueue,
} from "../components/DashboardOverview";
import { RecentRecordings } from "../components/RecentRecordings";
import { UploadPanel } from "../components/UploadPanel";
import { UploadQueuePanel } from "../components/UploadQueuePanel";
import { Button } from "../components/ui";
import type { TranscriptionPhase } from "../hooks/useTranscriptionJob";
import type {
  UploadQueueInput,
  UploadQueueItem,
} from "../hooks/useUploadQueue";
import type { JobStatus, MeetingSummary } from "../types/api";

export function useTerminalMeetingRefresh(
  phase: TranscriptionPhase,
  jobStatus: JobStatus | null,
  refetch: () => Promise<void>,
) {
  const shouldRefresh =
    phase === "failed" || jobStatus === "completed" || jobStatus === "failed";

  useEffect(() => {
    if (shouldRefresh) void refetch();
  }, [refetch, shouldRefresh]);
}

export interface DashboardPageProps {
  meetings: MeetingSummary[];
  isLoading: boolean;
  uploadItems: UploadQueueItem[];
  onEnqueue: (inputs: UploadQueueInput[]) => void;
  onCancelUpload: (id: string) => void;
  onRetryUpload: (id: string) => void;
  onRemoveUpload: (id: string) => void;
  onOpenMeeting: (meeting: MeetingSummary) => void;
}

export function DashboardPage({
  meetings,
  isLoading,
  uploadItems,
  onEnqueue,
  onCancelUpload,
  onRetryUpload,
  onRemoveUpload,
  onOpenMeeting,
}: DashboardPageProps) {
  const activeMeetings = meetings.filter((meeting) => !meeting.archived_at);

  return (
    <div className="dashboard-page dashboard-page--overview">
      <header className="page-header">
        <div>
          <p className="eyebrow">Workspace cục bộ</p>
          <h1 tabIndex={-1}>Tổng quan</h1>
          <p>Nắm nhanh tình trạng bản ghi và bắt đầu công việc tiếp theo.</p>
        </div>
        <Button onClick={() => navigate("/recordings/new")}>
          Tạo bản ghi mới
        </Button>
      </header>

      <DashboardOverview meetings={activeMeetings} isLoading={isLoading} />

      <div className="dashboard-overview-grid">
        <div className="dashboard-overview-main">
          <section
            className="dashboard-quick-upload"
            aria-labelledby="quick-upload-title"
          >
            <div className="section-title-row">
              <div>
                <p className="eyebrow">Bắt đầu nhanh</p>
                <h2 id="quick-upload-title">Tải âm thanh</h2>
              </div>
              <Button
                variant="ghost"
                onClick={() => navigate("/recordings/new")}
              >
                Mở trang tạo bản ghi
              </Button>
            </div>
            <UploadPanel onStart={onEnqueue} />
          </section>

          {uploadItems.length > 0 ? (
            <UploadQueuePanel
              items={uploadItems}
              onCancel={onCancelUpload}
              onRetry={onRetryUpload}
              onRemove={onRemoveUpload}
              onOpenProcessing={() => navigate("/processing")}
            />
          ) : null}

          <RecentRecordings
            meetings={activeMeetings}
            isLoading={isLoading}
            onOpenMeeting={onOpenMeeting}
            limit={5}
          />
        </div>

        <aside className="dashboard-overview-side" aria-label="Hàng đợi xử lý">
          <ProcessingQueue
            meetings={activeMeetings}
            onViewAll={() => navigate("/processing")}
            limit={4}
          />
        </aside>
      </div>
    </div>
  );
}
