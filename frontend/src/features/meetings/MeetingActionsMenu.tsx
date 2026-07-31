import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import {
  ApiError,
  archiveMeeting,
  downloadTranscriptExport,
  restoreMeeting,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ui";
import { useDeleteMeeting } from "../../hooks/useDeleteMeeting";
import { useRetryMeeting } from "../../hooks/useRetryMeeting";
import type { MeetingSummary } from "../../types/api";
import { meetingTitle } from "./meetingFormatters";

export interface MeetingActionsMenuProps {
  meeting: MeetingSummary;
  onOpenMeeting: (meeting: MeetingSummary) => void;
  onDeleted: (meetingId: string, wasAlreadyDeleted: boolean) => void;
  onRetryAccepted: (meetingId: string, jobId: string) => void;
  onRetryMissing: (meetingId: string) => void;
  onArchived: (meetingId: string, archivedAt: string) => void;
  onRestored: (meetingId: string) => void;
}

interface MenuPosition { top: number; left: number }

export function MeetingActionsMenu({
  meeting,
  onOpenMeeting,
  onDeleted,
  onRetryAccepted,
  onRetryMissing,
  onArchived,
  onRestored,
}: MeetingActionsMenuProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [isArchivePending, setIsArchivePending] = useState(false);
  const [position, setPosition] = useState<MenuPosition>({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const exportControllerRef = useRef<AbortController | null>(null);
  const archiveControllerRef = useRef<AbortController | null>(null);
  const { status: deleteStatus, error: deleteError, isDeleting, submit: submitDelete, reset: resetDelete } = useDeleteMeeting(meeting.id);
  const { status: retryStatus, error: retryError, isRetrying, submit: submitRetry } = useRetryMeeting(meeting.id);
  const title = meetingTitle(meeting.title, meeting.original_filename);
  const isTerminal = meeting.status === "completed" || meeting.status === "failed";
  const isArchived = Boolean(meeting.archived_at);

  useEffect(() => () => {
    exportControllerRef.current?.abort();
    archiveControllerRef.current?.abort();
  }, []);

  useEffect(() => {
    if (!isOpen || isDeleteOpen) {
      return;
    }
    const closeOutside = (event: PointerEvent) => {
      const target = event.target;
      if (
        target instanceof Node &&
        !triggerRef.current?.contains(target) &&
        !menuRef.current?.contains(target)
      ) {
        setIsOpen(false);
      }
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setIsOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [isDeleteOpen, isOpen]);

  useEffect(() => {
    if (isOpen) {
      window.requestAnimationFrame(() => {
        menuRef.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
      });
    }
  }, [isOpen]);

  const openMenu = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (rect) {
      const width = 218;
      const estimatedHeight = meeting.status === "failed" ? 238 : 194;
      const opensUp = window.innerHeight - rect.bottom < estimatedHeight && rect.top > estimatedHeight;
      setPosition({
        top: opensUp ? Math.max(8, rect.top - estimatedHeight - 6) : rect.bottom + 6,
        left: Math.min(Math.max(8, rect.right - width), window.innerWidth - width - 8),
      });
    }
    setExportError(null);
    setArchiveError(null);
    setIsOpen(true);
  };

  const changeArchiveState = async () => {
    if (isArchivePending) return;
    const controller = new AbortController();
    archiveControllerRef.current = controller;
    setIsArchivePending(true);
    setArchiveError(null);
    try {
      const result = isArchived
        ? await restoreMeeting(meeting.id, controller.signal)
        : await archiveMeeting(meeting.id, controller.signal);
      setIsOpen(false);
      if (isArchived) {
        onRestored(result.meeting_id);
      } else if (result.archived_at) {
        onArchived(result.meeting_id, result.archived_at);
      }
      triggerRef.current?.focus();
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) {
        setArchiveError(
          error instanceof ApiError
            ? error.message
            : "Không thể cập nhật trạng thái lưu trữ. Vui lòng thử lại.",
        );
      }
    } finally {
      if (archiveControllerRef.current === controller) archiveControllerRef.current = null;
      setIsArchivePending(false);
    }
  };

  const downloadTranscript = async () => {
    if (isExporting) return;
    const controller = new AbortController();
    exportControllerRef.current = controller;
    setIsExporting(true);
    setExportError(null);
    try {
      const download = await downloadTranscriptExport(meeting.id, "txt", controller.signal);
      const objectUrl = URL.createObjectURL(download.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = download.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
      setIsOpen(false);
      triggerRef.current?.focus();
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) {
        setExportError(error instanceof ApiError ? error.message : "Không thể tải transcript. Vui lòng thử lại.");
      }
    } finally {
      if (exportControllerRef.current === controller) exportControllerRef.current = null;
      setIsExporting(false);
    }
  };

  const retry = async () => {
    const result = await submitRetry();
    if (result?.kind === "accepted") {
      setIsOpen(false);
      onRetryAccepted(result.meetingId, result.jobId);
    } else if (result?.kind === "missing") {
      setIsOpen(false);
      onRetryMissing(result.meetingId);
    }
  };

  const confirmDelete = async () => {
    const result = await submitDelete();
    if (result) {
      setIsDeleteOpen(false);
      setIsOpen(false);
      onDeleted(result.meetingId, result.wasAlreadyDeleted);
    }
  };

  return (
    <div className="meeting-row-menu">
      <button
        ref={triggerRef}
        type="button"
        aria-label={`Thao tác với ${title}`}
        aria-haspopup="menu"
        aria-expanded={isOpen}
        onClick={() => (isOpen ? setIsOpen(false) : openMenu())}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></svg>
      </button>

      {isOpen ? createPortal(
        <div
          ref={menuRef}
          className="meeting-row-menu__popover"
          role="menu"
          aria-label={`Thao tác với ${title}`}
          style={position}
          onKeyDown={(event) => {
            if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
            event.preventDefault();
            const items = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
            const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement);
            const nextIndex = event.key === "ArrowDown"
              ? (currentIndex + 1) % items.length
              : (currentIndex - 1 + items.length) % items.length;
            items[nextIndex]?.focus();
          }}
        >
          {isTerminal ? <button role="menuitem" type="button" onClick={() => onOpenMeeting(meeting)}>Mở chi tiết</button> : null}
          {meeting.status === "completed" ? (
            <button role="menuitem" type="button" disabled={isExporting} onClick={() => void downloadTranscript()}>
              {isExporting ? "Đang chuẩn bị…" : "Tải transcript (.txt)"}
            </button>
          ) : null}
          {meeting.status === "failed" ? (
            <button role="menuitem" type="button" disabled={isRetrying} onClick={() => void retry()}>
              {isRetrying ? "Đang xử lý…" : "Xử lý lại"}
            </button>
          ) : null}
          {isTerminal ? (
            <button role="menuitem" type="button" disabled={isArchivePending} onClick={() => void changeArchiveState()}>
              {isArchivePending
                ? "Đang cập nhật…"
                : isArchived
                  ? "Khôi phục khỏi lưu trữ"
                  : "Chuyển vào lưu trữ"}
            </button>
          ) : null}
          {exportError ? <p className="meeting-row-menu__error" role="alert">{exportError}</p> : null}
          {retryStatus === "error" && retryError ? <p className="meeting-row-menu__error" role="alert">{retryError}</p> : null}
          {archiveError ? <p className="meeting-row-menu__error" role="alert">{archiveError}</p> : null}
          {isTerminal ? (
            <button
              className="meeting-row-menu__danger"
              role="menuitem"
              type="button"
              onClick={() => {
                resetDelete();
                setIsDeleteOpen(true);
              }}
            >
              Xóa cuộc họp
            </button>
          ) : null}
        </div>,
        document.body,
      ) : null}

      <ConfirmDialog
        isOpen={isDeleteOpen}
        title="Xóa cuộc họp này?"
        description={<p>Audio, transcript và dữ liệu chỉnh sửa sẽ bị xóa khỏi máy này và không thể khôi phục.</p>}
        confirmLabel="Xóa cuộc họp"
        isPending={isDeleting}
        pendingLabel="Đang xóa…"
        error={deleteStatus === "error" ? deleteError : null}
        onCancel={() => {
          if (!isDeleting) {
            setIsDeleteOpen(false);
            resetDelete();
          }
        }}
        onConfirm={() => void confirmDelete()}
      />
    </div>
  );
}
