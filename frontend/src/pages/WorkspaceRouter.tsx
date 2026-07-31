import { useEffect, useMemo, useRef, useState } from "react";

import {
  appPathname,
  isKnownAppPath,
  legacyRedirect,
  meetingIdFromPath,
  meetingPath,
  navigate,
  useAppLocation,
} from "../app/navigation";
import { AppShell } from "../components/app-shell/AppShell";
import { Button, ErrorState, Skeleton, Toast } from "../components/ui";
import { useMeetings } from "../hooks/useMeetings";
import { useServiceHealth } from "../hooks/useServiceHealth";
import { useUploadQueue } from "../hooks/useUploadQueue";
import type { MeetingSummary } from "../types/api";
import { ArchivePage } from "./ArchivePage";
import { DashboardPage } from "./DashboardPage";
import { MeetingDetailPage } from "./MeetingDetailPage";
import type { MeetingPageActions } from "./meetingPageTypes";
import { NewRecordingPage } from "./NewRecordingPage";
import { ProcessingPage } from "./ProcessingPage";
import { RecordingsPage } from "./RecordingsPage";
import { SettingsPage } from "./SettingsPage";

export function WorkspaceRouter() {
  const location = useAppLocation();
  const rawPathname = appPathname(location);
  const redirectTarget =
    legacyRedirect(rawPathname) ??
    (!isKnownAppPath(rawPathname) ? "/dashboard" : null);
  const pathname = redirectTarget ?? rawPathname;
  const routeMeetingId = meetingIdFromPath(pathname);
  const returnPathRef = useRef("/recordings");
  const [notice, setNotice] = useState<string | null>(null);
  const {
    meetings,
    isLoading,
    error,
    refetch,
    removeMeeting,
    markMeetingRetryAccepted,
    markMeetingArchived,
    markMeetingRestored,
  } = useMeetings();
  const serviceHealth = useServiceHealth();
  const uploadQueue = useUploadQueue({
    concurrency: 2,
    onQueued: (item) => {
      setNotice(
        `Đã tải “${item.fileName}” lên. VietMeet đang xử lý transcript.`,
      );
      void refetch();
      navigate("/processing");
    },
  });

  useEffect(() => {
    if (redirectTarget) navigate(redirectTarget, { replace: true });
  }, [redirectTarget]);

  const activeMeetings = useMemo(
    () => meetings.filter((meeting) => !meeting.archived_at),
    [meetings],
  );
  const archivedMeetings = useMemo(
    () => meetings.filter((meeting) => Boolean(meeting.archived_at)),
    [meetings],
  );
  const navigationCounts = {
    processing:
      activeMeetings.filter(
        (meeting) =>
          meeting.status === "pending" || meeting.status === "processing",
      ).length +
      uploadQueue.items.filter(
        (item) => item.status === "waiting" || item.status === "uploading",
      ).length,
    archive: archivedMeetings.length,
  };

  const openMeeting = (meeting: MeetingSummary) => {
    if (meeting.status === "pending" || meeting.status === "processing") {
      navigate("/processing");
      return;
    }
    setNotice(null);
    returnPathRef.current =
      location.startsWith("/recordings") || location.startsWith("/archive")
        ? location
        : "/recordings";
    navigate(meetingPath(meeting.id));
  };

  const handleDeleted = (meetingId: string, wasAlreadyDeleted: boolean) => {
    removeMeeting(meetingId);
    if (routeMeetingId === meetingId)
      navigate("/recordings", { replace: true });
    setNotice(
      wasAlreadyDeleted
        ? "Bản ghi không còn tồn tại. Danh sách đã được cập nhật."
        : "Đã xóa bản ghi và dữ liệu liên quan khỏi máy.",
    );
    void refetch();
  };

  const handleRetryAccepted = (meetingId: string, _jobId: string) => {
    markMeetingRetryAccepted(meetingId);
    setNotice("Đã đưa bản ghi trở lại hàng đợi xử lý.");
    void refetch();
    if (routeMeetingId === meetingId)
      navigate("/processing", { replace: true });
  };

  const handleRetryMissing = (meetingId: string) => {
    removeMeeting(meetingId);
    setNotice("Bản ghi không còn tồn tại. Danh sách đã được cập nhật.");
    void refetch();
    if (routeMeetingId === meetingId)
      navigate("/recordings", { replace: true });
  };

  const actions: MeetingPageActions = {
    onOpenMeeting: openMeeting,
    onDeleted: handleDeleted,
    onRetryAccepted: handleRetryAccepted,
    onRetryMissing: handleRetryMissing,
    onArchived: (meetingId, archivedAt) => {
      markMeetingArchived(meetingId, archivedAt);
      setNotice(
        "Đã chuyển bản ghi vào lưu trữ. Bạn có thể khôi phục bất cứ lúc nào.",
      );
    },
    onRestored: (meetingId) => {
      markMeetingRestored(meetingId);
      setNotice("Đã khôi phục bản ghi về thư viện chính.");
    },
  };

  let page;
  if (routeMeetingId) {
    const meeting = meetings.find((item) => item.id === routeMeetingId);
    page = meeting ? (
      <MeetingDetailPage
        meeting={meeting}
        onBack={() => navigate(returnPathRef.current)}
        onDeleted={handleDeleted}
        onRetryAccepted={handleRetryAccepted}
        onRetryMissing={handleRetryMissing}
      />
    ) : (
      <div className="direct-meeting-state">
        {isLoading ? (
          <div aria-label="Đang tải chi tiết bản ghi">
            <Skeleton width="40%" height="30px" />
            <Skeleton width="100%" height="220px" />
          </div>
        ) : (
          <ErrorState
            title="Không tìm thấy bản ghi"
            message="Liên kết không còn hợp lệ hoặc bản ghi đã bị xóa."
            action={
              <Button
                onClick={() => navigate("/recordings", { replace: true })}
              >
                Về danh sách bản ghi
              </Button>
            }
          />
        )}
      </div>
    );
  } else if (pathname === "/recordings") {
    page = (
      <RecordingsPage
        {...actions}
        meetings={meetings}
        isLoading={isLoading}
        error={error}
        onRetryLoad={() => void refetch()}
        notice={notice}
        onDismissNotice={() => setNotice(null)}
        onBulkArchived={(items) => {
          items.forEach((item) =>
            markMeetingArchived(item.meetingId, item.archivedAt),
          );
          setNotice(
            `Đã chuyển ${items.length} bản ghi vào lưu trữ. Bạn có thể khôi phục bất cứ lúc nào.`,
          );
        }}
        onBulkDeleted={(meetingIds) => {
          meetingIds.forEach(removeMeeting);
          setNotice(
            `Đã xóa ${meetingIds.length} bản ghi và dữ liệu liên quan khỏi máy.`,
          );
          void refetch();
        }}
      />
    );
  } else if (pathname === "/recordings/new") {
    page = (
      <NewRecordingPage
        items={uploadQueue.items}
        onEnqueue={uploadQueue.enqueue}
        onCancel={uploadQueue.cancel}
        onRetry={uploadQueue.retry}
        onRemove={uploadQueue.remove}
      />
    );
  } else if (pathname === "/processing") {
    page = (
      <ProcessingPage
        {...actions}
        meetings={meetings}
        uploadItems={uploadQueue.items}
        isLoading={isLoading}
        error={error}
        onRetryLoad={() => void refetch()}
        onCancelUpload={uploadQueue.cancel}
        onRetryUpload={uploadQueue.retry}
        onRemoveUpload={uploadQueue.remove}
        notice={notice}
        onDismissNotice={() => setNotice(null)}
      />
    );
  } else if (pathname === "/archive") {
    page = (
      <ArchivePage
        {...actions}
        meetings={meetings}
        isLoading={isLoading}
        error={error}
        onRetryLoad={() => void refetch()}
        notice={notice}
        onDismissNotice={() => setNotice(null)}
      />
    );
  } else if (pathname === "/settings") {
    page = (
      <SettingsPage
        serviceStatus={serviceHealth.status}
        onCheckService={() => void serviceHealth.check()}
      />
    );
  } else {
    page = (
      <DashboardPage
        meetings={meetings}
        isLoading={isLoading}
        uploadItems={uploadQueue.items}
        onEnqueue={uploadQueue.enqueue}
        onCancelUpload={uploadQueue.cancel}
        onRetryUpload={uploadQueue.retry}
        onRemoveUpload={uploadQueue.remove}
        onOpenMeeting={openMeeting}
      />
    );
  }

  return (
    <AppShell
      variant={routeMeetingId ? "detail" : "dashboard"}
      navigationCounts={navigationCounts}
      serviceStatus={serviceHealth.status}
    >
      {redirectTarget ? (
        <Toast
          message="Đã chuyển đến trang Tổng quan."
          onDismiss={() => undefined}
        />
      ) : null}
      {page}
    </AppShell>
  );
}
