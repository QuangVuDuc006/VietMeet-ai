import { useEffect, useMemo, useState } from "react";

import { navigate, useAppLocation } from "../app/navigation";
import { Button, Toast } from "../components/ui";
import { MeetingFilters } from "../features/meetings/MeetingFilters";
import { MeetingHistory } from "../features/meetings/MeetingHistory";
import { MeetingPagination } from "../features/meetings/MeetingPagination";
import {
  BulkRecordingActions,
  type BulkArchivedMeeting,
} from "../features/meetings/BulkRecordingActions";
import {
  MEETING_PAGE_SIZE,
  meetingQueryString,
  queryMeetings,
  readMeetingQuery,
  type MeetingSort,
  type MeetingStatusFilter,
} from "../features/meetings/meetingQuery";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import type { MeetingSummary } from "../types/api";
import type { MeetingPageActions } from "./meetingPageTypes";

export interface RecordingsPageProps extends MeetingPageActions {
  meetings: MeetingSummary[];
  isLoading: boolean;
  error: string | null;
  onRetryLoad: () => void;
  notice?: string | null;
  onDismissNotice?: () => void;
  onBulkArchived: (meetings: BulkArchivedMeeting[]) => void;
  onBulkDeleted: (meetingIds: string[]) => void;
}

export function RecordingsPage({
  meetings,
  isLoading,
  error,
  onRetryLoad,
  notice,
  onDismissNotice,
  onBulkArchived,
  onBulkDeleted,
  ...actions
}: RecordingsPageProps) {
  const location = useAppLocation();
  const initialQuery = useMemo(
    () => readMeetingQuery(window.location.search),
    [],
  );
  const [search, setSearch] = useState(initialQuery.search);
  const [status, setStatus] = useState<MeetingStatusFilter>(
    initialQuery.status,
  );
  const [sort, setSort] = useState<MeetingSort>(initialQuery.sort);
  const [page, setPage] = useState(initialQuery.page);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const debouncedSearch = useDebouncedValue(search);
  const activeMeetings = useMemo(
    () => meetings.filter((meeting) => !meeting.archived_at),
    [meetings],
  );
  const query = useMemo(
    () => ({ search: debouncedSearch, status, sort, page }),
    [debouncedSearch, page, sort, status],
  );
  const results = useMemo(
    () => queryMeetings(activeMeetings, query),
    [activeMeetings, query],
  );
  const counts = useMemo(
    () => ({
      all: activeMeetings.length,
      pending: activeMeetings.filter((meeting) => meeting.status === "pending")
        .length,
      processing: activeMeetings.filter(
        (meeting) => meeting.status === "processing",
      ).length,
      completed: activeMeetings.filter(
        (meeting) => meeting.status === "completed",
      ).length,
      failed: activeMeetings.filter((meeting) => meeting.status === "failed")
        .length,
    }),
    [activeMeetings],
  );
  const selectedMeetings = useMemo(
    () =>
      activeMeetings.filter((meeting) => selectedIds.has(meeting.id)),
    [activeMeetings, selectedIds],
  );

  useEffect(() => {
    const next = readMeetingQuery(window.location.search);
    setSearch(next.search);
    setStatus(next.status);
    setSort(next.sort);
    setPage(next.page);
  }, [location]);

  useEffect(() => {
    if (results.page !== page) {
      setPage(results.page);
      return;
    }
    navigate(
      `/recordings${meetingQueryString({ ...query, page: results.page })}`,
      { replace: true },
    );
  }, [page, query, results.page]);

  useEffect(() => {
    const selectableIds = new Set(
      activeMeetings
        .filter(
          (meeting) =>
            meeting.status === "completed" || meeting.status === "failed",
        )
        .map((meeting) => meeting.id),
    );
    setSelectedIds(
      (current) =>
        new Set([...current].filter((meetingId) => selectableIds.has(meetingId))),
    );
  }, [activeMeetings]);

  const updateMeetingSelection = (meetingId: string, selected: boolean) => {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (selected) next.add(meetingId);
      else next.delete(meetingId);
      return next;
    });
  };

  const updateVisibleSelection = (
    meetingIds: string[],
    selected: boolean,
  ) => {
    setSelectedIds((current) => {
      const next = new Set(current);
      meetingIds.forEach((meetingId) => {
        if (selected) next.add(meetingId);
        else next.delete(meetingId);
      });
      return next;
    });
  };

  const resetFilters = () => {
    setSearch("");
    setStatus("all");
    setSort("newest");
    setPage(1);
  };

  return (
    <div className="dashboard-page recordings-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Thư viện workspace</p>
          <h1 tabIndex={-1}>Bản ghi</h1>
          <p>Tìm kiếm, lọc và quản lý toàn bộ audio cùng transcript đã tạo.</p>
        </div>
        <Button onClick={() => navigate("/recordings/new")}>
          Tạo bản ghi mới
        </Button>
      </header>

      <Toast
        message={notice ?? null}
        onDismiss={onDismissNotice ?? (() => undefined)}
      />

      <section className="dashboard-meetings" aria-label="Toàn bộ bản ghi">
        <MeetingFilters
          search={search}
          status={status}
          sort={sort}
          isSearchPending={search !== debouncedSearch}
          counts={counts}
          onSearchChange={(value) => {
            setSearch(value);
            setPage(1);
          }}
          onStatusChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          onSortChange={(value) => {
            setSort(value);
            setPage(1);
          }}
          onClear={resetFilters}
        />
        <BulkRecordingActions
          meetings={selectedMeetings}
          onArchived={onBulkArchived}
          onDeleted={onBulkDeleted}
          onSelectionChange={(meetingIds) => setSelectedIds(new Set(meetingIds))}
        />
        <MeetingHistory
          meetings={results.meetings}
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
          totalCount={results.total}
          activeQuery={debouncedSearch}
          onClearFilters={
            activeMeetings.length === 0 ? undefined : resetFilters
          }
          emptyTitle="Chưa có bản ghi nào"
          emptyDescription="Tải lên một hoặc nhiều tệp âm thanh để tạo bản ghi đầu tiên."
          selection={{
            selectedIds,
            onMeetingChange: updateMeetingSelection,
            onVisibleChange: updateVisibleSelection,
          }}
        />
        <MeetingPagination
          page={results.page}
          pageCount={results.pageCount}
          total={results.total}
          pageSize={MEETING_PAGE_SIZE}
          onPageChange={setPage}
        />
      </section>
    </div>
  );
}
