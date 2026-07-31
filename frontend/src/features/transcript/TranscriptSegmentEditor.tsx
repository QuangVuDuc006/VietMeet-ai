import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import { Button } from "../../components/ui";
import type { TranscriptSegment } from "../../types/api";
import { formatTimestamp } from "../../utils/formatTime";

export const MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH = 10_000;

export interface TranscriptSegmentEditorProps {
  segment: TranscriptSegment;
  isActive: boolean;
  setContainerRef: (element: HTMLElement | null) => void;
  onSeek: () => void;
  onSave: (
    segmentId: string,
    text: string,
  ) => Promise<TranscriptSegment>;
  onSaved: (segment: TranscriptSegment) => void;
  onCancel: () => void;
}

function readableSaveError(error: unknown): string {
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "Không thể lưu thay đổi. Kiểm tra kết nối và thử lại.";
}

export function TranscriptSegmentEditor({
  segment,
  isActive,
  setContainerRef,
  onSeek,
  onSave,
  onSaved,
  onCancel,
}: TranscriptSegmentEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [draft, setDraft] = useState(segment.text);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [escapeIsArmed, setEscapeIsArmed] = useState(false);
  const normalizedDraft = draft.trim();
  const hasChanges = normalizedDraft !== segment.text;
  const validationMessage =
    normalizedDraft.length === 0
      ? "Nội dung phân đoạn không được để trống."
      : draft.length > MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH
        ? `Nội dung không được vượt quá ${MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH.toLocaleString(
            "vi-VN",
          )} ký tự.`
        : null;
  const canSave =
    hasChanges && validationMessage === null && !isSaving;
  const textareaId = `transcript-segment-editor-${segment.id}`;
  const statusId = `${textareaId}-status`;

  useEffect(() => {
    textareaRef.current?.focus();
  }, []);

  const save = async () => {
    if (!canSave) {
      return;
    }
    setIsSaving(true);
    setSaveError(null);
    setEscapeIsArmed(false);
    try {
      const updatedSegment = await onSave(segment.id, normalizedDraft);
      onSaved(updatedSegment);
    } catch (error) {
      setSaveError(readableSaveError(error));
    } finally {
      setIsSaving(false);
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === "Enter" &&
      (event.ctrlKey || event.metaKey)
    ) {
      event.preventDefault();
      void save();
      return;
    }
    if (event.key !== "Escape" || isSaving) {
      return;
    }

    event.preventDefault();
    if (!hasChanges || escapeIsArmed) {
      onCancel();
      return;
    }
    setEscapeIsArmed(true);
  };

  return (
    <article
      ref={setContainerRef}
      className="transcript-segment-editor"
      aria-current={isActive ? "true" : undefined}
      aria-label={`Chỉnh sửa phân đoạn tại ${formatTimestamp(
        segment.start_time,
      )}`}
    >
      <button
        className="transcript-segment-editor__time"
        type="button"
        onClick={onSeek}
        aria-label={`Đi đến ${formatTimestamp(segment.start_time)}`}
      >
        {formatTimestamp(segment.start_time)}
        {isActive ? <span>Đang phát</span> : null}
      </button>

      <div className="transcript-segment-editor__field">
        <label htmlFor={textareaId}>
          Nội dung phân đoạn
        </label>
        <textarea
          ref={textareaRef}
          id={textareaId}
          value={draft}
          rows={4}
          maxLength={MAX_TRANSCRIPT_SEGMENT_TEXT_LENGTH}
          aria-describedby={statusId}
          aria-invalid={validationMessage !== null}
          onChange={(event) => {
            setDraft(event.currentTarget.value);
            setSaveError(null);
            setEscapeIsArmed(false);
          }}
          onKeyDown={handleKeyDown}
        />

        <div id={statusId} className="transcript-segment-editor__status">
          {saveError ? (
            <span className="transcript-segment-editor__error" role="alert">
              {saveError} Nội dung bạn nhập vẫn được giữ lại.
            </span>
          ) : validationMessage ? (
            <span className="transcript-segment-editor__validation" role="alert">
              {validationMessage}
            </span>
          ) : escapeIsArmed ? (
            <span role="status">
              Nhấn Escape lần nữa để hủy thay đổi chưa lưu.
            </span>
          ) : isSaving ? (
            <span role="status">Đang lưu thay đổi…</span>
          ) : hasChanges ? (
            <span role="status">Có thay đổi chưa lưu.</span>
          ) : (
            <span>Chưa có thay đổi.</span>
          )}
        </div>

        <div className="transcript-segment-editor__footer">
          <span className="transcript-segment-editor__shortcut">
            Ctrl/Cmd + Enter để lưu
          </span>
          <div className="transcript-segment-editor__actions">
            <Button
              variant="ghost"
              disabled={isSaving}
              onClick={onCancel}
            >
              Hủy
            </Button>
            <Button
              isLoading={isSaving}
              loadingLabel="Đang lưu"
              disabled={!canSave}
              onClick={() => void save()}
            >
              {saveError ? "Thử lưu lại" : "Lưu thay đổi"}
            </Button>
          </div>
        </div>
      </div>
    </article>
  );
}
