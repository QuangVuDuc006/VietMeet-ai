import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  archiveMeeting,
  deleteMeeting,
} from "../../api/client";
import { Button, ConfirmDialog } from "../../components/ui";
import type { MeetingSummary } from "../../types/api";

export interface BulkArchivedMeeting {
  meetingId: string;
  archivedAt: string;
}

export interface BulkRecordingActionsProps {
  meetings: MeetingSummary[];
  onArchived: (meetings: BulkArchivedMeeting[]) => void;
  onDeleted: (meetingIds: string[]) => void;
  onSelectionChange: (meetingIds: string[]) => void;
}

function failureMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.message.trim()) return error.message;
  return fallback;
}

function deleteFailureMessage(error: unknown): string {
  if (
    error instanceof ApiError &&
    (error.status === 409 || error.code === "meeting_deletion_in_progress")
  ) {
    return "Một hoặc nhiều bản ghi đang được xử lý. Hãy chờ xử lý kết thúc rồi thử lại.";
  }
  if (
    error instanceof ApiError &&
    (error.code === "meeting_storage_cleanup_failed" ||
      error.code === "meeting_storage_reference_invalid")
  ) {
    return "Không thể dọn dẹp tệp trên máy. Dữ liệu của các bản ghi lỗi vẫn được giữ nguyên.";
  }
  return failureMessage(
    error,
    "Không thể xóa các bản ghi đã chọn. Vui lòng thử lại.",
  );
}

export function BulkRecordingActions({
  meetings,
  onArchived,
  onDeleted,
  onSelectionChange,
}: BulkRecordingActionsProps) {
  const [pendingAction, setPendingAction] = useState<
    "archive" | "delete" | null
  >(null);
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
    },
    [],
  );

  if (meetings.length === 0) return null;

  const archiveSelected = async () => {
    if (pendingAction) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setPendingAction("archive");
    setArchiveError(null);

    const results = await Promise.allSettled(
      meetings.map((meeting) => archiveMeeting(meeting.id, controller.signal)),
    );
    const archived: BulkArchivedMeeting[] = [];
    const failedIds: string[] = [];
    let firstError: unknown;

    results.forEach((result, index) => {
      if (result.status === "fulfilled" && result.value.archived_at) {
        archived.push({
          meetingId: result.value.meeting_id,
          archivedAt: result.value.archived_at,
        });
      } else {
        failedIds.push(meetings[index].id);
        if (!firstError && result.status === "rejected") firstError = result.reason;
      }
    });

    if (archived.length > 0) onArchived(archived);
    onSelectionChange(failedIds);
    if (failedIds.length > 0) {
      setArchiveError(
        `${archived.length > 0 ? `Đã lưu trữ ${archived.length}/${meetings.length} bản ghi. ` : ""}${failureMessage(
          firstError,
          "Không thể lưu trữ các bản ghi đã chọn. Vui lòng thử lại.",
        )}`,
      );
    }
    if (controllerRef.current === controller) controllerRef.current = null;
    setPendingAction(null);
  };

  const deleteSelected = async () => {
    if (pendingAction) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setPendingAction("delete");
    setDeleteError(null);

    const results = await Promise.allSettled(
      meetings.map((meeting) => deleteMeeting(meeting.id, controller.signal)),
    );
    const deletedIds: string[] = [];
    const failedIds: string[] = [];
    let firstError: unknown;

    results.forEach((result, index) => {
      const wasAlreadyDeleted =
        result.status === "rejected" &&
        result.reason instanceof ApiError &&
        (result.reason.status === 404 ||
          result.reason.code === "meeting_not_found");
      if (result.status === "fulfilled" || wasAlreadyDeleted) {
        deletedIds.push(meetings[index].id);
      } else {
        failedIds.push(meetings[index].id);
        if (!firstError) firstError = result.reason;
      }
    });

    if (deletedIds.length > 0) onDeleted(deletedIds);
    onSelectionChange(failedIds);
    if (failedIds.length === 0) {
      setIsDeleteOpen(false);
    } else {
      setDeleteError(
        `${deletedIds.length > 0 ? `Đã xóa ${deletedIds.length}/${meetings.length} bản ghi. ` : ""}${deleteFailureMessage(firstError)}`,
      );
    }
    if (controllerRef.current === controller) controllerRef.current = null;
    setPendingAction(null);
  };

  return (
    <>
      <div
        className="recordings-bulk-actions"
        role="region"
        aria-label="Thao tác với các bản ghi đã chọn"
      >
        <div className="recordings-bulk-actions__summary" aria-live="polite">
          <span aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="m5 12 4 4L19 6" />
            </svg>
          </span>
          <strong>{meetings.length} bản ghi đã chọn</strong>
        </div>
        <div className="recordings-bulk-actions__controls">
          <Button
            variant="ghost"
            disabled={Boolean(pendingAction)}
            onClick={() => onSelectionChange([])}
          >
            Bỏ chọn
          </Button>
          <Button
            variant="secondary"
            isLoading={pendingAction === "archive"}
            loadingLabel="Đang lưu trữ…"
            disabled={Boolean(pendingAction)}
            onClick={() => void archiveSelected()}
          >
            Lưu trữ
          </Button>
          <Button
            variant="danger"
            disabled={Boolean(pendingAction)}
            onClick={() => {
              setDeleteError(null);
              setIsDeleteOpen(true);
            }}
          >
            Xóa
          </Button>
        </div>
      </div>
      {archiveError ? (
        <p className="recordings-bulk-actions__error" role="alert">
          {archiveError}
        </p>
      ) : null}

      <ConfirmDialog
        isOpen={isDeleteOpen}
        title={`Xóa ${meetings.length} bản ghi đã chọn?`}
        description={
          <p>
            Audio, transcript và dữ liệu chỉnh sửa của các bản ghi này sẽ bị
            xóa khỏi máy và không thể khôi phục.
          </p>
        }
        confirmLabel={`Xóa ${meetings.length} bản ghi`}
        isPending={pendingAction === "delete"}
        pendingLabel="Đang xóa…"
        error={deleteError}
        onCancel={() => {
          if (!pendingAction) {
            setIsDeleteOpen(false);
            setDeleteError(null);
          }
        }}
        onConfirm={() => void deleteSelected()}
      />
    </>
  );
}
