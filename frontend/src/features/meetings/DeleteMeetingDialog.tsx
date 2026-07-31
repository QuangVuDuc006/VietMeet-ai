import { useRef, useState } from "react";

import { Button, ConfirmDialog } from "../../components/ui";
import { useDeleteMeeting } from "../../hooks/useDeleteMeeting";

export interface DeleteMeetingDialogProps {
  meetingId: string;
  onDeleted: (meetingId: string, wasAlreadyDeleted: boolean) => void;
}

function TrashIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5" />
    </svg>
  );
}

export function DeleteMeetingDialog({
  meetingId,
  onDeleted,
}: DeleteMeetingDialogProps) {
  const [isOpen, setIsOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const { status, error, isDeleting, submit, reset } =
    useDeleteMeeting(meetingId);

  const close = () => {
    if (isDeleting) {
      return;
    }
    setIsOpen(false);
    reset();
  };

  const confirm = async () => {
    const result = await submit();
    if (result) {
      setIsOpen(false);
      onDeleted(result.meetingId, result.wasAlreadyDeleted);
    }
  };

  return (
    <section
      id="meeting-danger-zone"
      className="meeting-danger-zone"
      aria-labelledby={`meeting-delete-title-${meetingId}`}
    >
      <div>
        <p className="eyebrow">Quản lý dữ liệu</p>
        <h2 id={`meeting-delete-title-${meetingId}`}>Xóa cuộc họp</h2>
        <p>
          Dùng khi bạn không còn cần audio, bản ghi và dữ liệu chỉnh sửa của
          cuộc họp này.
        </p>
      </div>
      <Button
        ref={triggerRef}
        className="meeting-delete-action"
        variant="secondary"
        onClick={() => {
          reset();
          setIsOpen(true);
        }}
      >
        <TrashIcon />
        Xóa cuộc họp
      </Button>

      <ConfirmDialog
        isOpen={isOpen}
        title="Xóa cuộc họp này?"
        description={
          <p>
            Audio, bản ghi, dữ liệu đã chỉnh sửa và dữ liệu liên quan sẽ bị
            xóa khỏi máy này và không thể khôi phục.
          </p>
        }
        cancelLabel="Hủy"
        confirmLabel="Xóa cuộc họp"
        pendingLabel="Đang xóa…"
        isPending={isDeleting}
        error={status === "error" ? error : null}
        onCancel={close}
        onConfirm={() => void confirm()}
      />
    </section>
  );
}
