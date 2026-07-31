import { useMemo, useState } from "react";

import { navigate } from "../app/navigation";
import { Button, Toast } from "../components/ui";
import { MeetingHistory } from "../features/meetings/MeetingHistory";
import type { MeetingSummary } from "../types/api";
import type { MeetingPageActions } from "./meetingPageTypes";

export interface ArchivePageProps extends MeetingPageActions {
  meetings: MeetingSummary[];
  isLoading: boolean;
  error: string | null;
  onRetryLoad: () => void;
  notice?: string | null;
  onDismissNotice?: () => void;
}

export function ArchivePage({
  meetings,
  isLoading,
  error,
  onRetryLoad,
  notice,
  onDismissNotice,
  ...actions
}: ArchivePageProps) {
  const [query, setQuery] = useState("");
  const archivedMeetings = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase("vi-VN");
    return meetings
      .filter((meeting) => Boolean(meeting.archived_at))
      .filter(
        (meeting) =>
          !normalized ||
          [meeting.title, meeting.original_filename]
            .filter((value): value is string => Boolean(value))
            .some((value) =>
              value.toLocaleLowerCase("vi-VN").includes(normalized),
            ),
      );
  }, [meetings, query]);

  return (
    <div className="dashboard-page archive-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Dữ liệu vẫn được giữ nguyên</p>
          <h1 tabIndex={-1}>Lưu trữ</h1>
          <p>
            Các bản ghi đã cất khỏi thư viện chính. Bạn có thể khôi phục hoặc
            xóa vĩnh viễn.
          </p>
        </div>
        <Button variant="secondary" onClick={() => navigate("/recordings")}>
          Về bản ghi
        </Button>
      </header>
      <Toast
        message={notice ?? null}
        onDismiss={onDismissNotice ?? (() => undefined)}
      />
      <label className="archive-search">
        <span>Tìm trong lưu trữ</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.currentTarget.value)}
          placeholder="Tên bản ghi hoặc tên tệp…"
        />
      </label>
      <MeetingHistory
        meetings={archivedMeetings}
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
        activeQuery={query}
        onClearFilters={query ? () => setQuery("") : undefined}
        emptyTitle="Chưa có bản ghi lưu trữ"
        emptyDescription="Bản ghi đã lưu trữ sẽ xuất hiện tại đây và vẫn giữ nguyên transcript cùng audio."
        showUploadAction={false}
      />
    </div>
  );
}
