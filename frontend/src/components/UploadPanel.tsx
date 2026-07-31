import { useId, useState } from "react";

import {
  formatFileSize,
  MAX_AUDIO_FILE_BYTES,
  validateAudioFile,
} from "../utils/fileValidation";

interface UploadPanelProps {
  onStart: (files: Array<{ file: File; title?: string }>) => void;
}

function UploadIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M12 16V5m0 0L8 9m4-4 4 4M5 14v4a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-4" />
    </svg>
  );
}

export function UploadPanel({
  onStart,
}: UploadPanelProps) {
  const fileInputId = useId();
  const titleInputId = useId();
  const [files, setFiles] = useState<File[]>([]);
  const [title, setTitle] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [validationMessage, setValidationMessage] = useState<string | null>(
    null,
  );

  const chooseFiles = (candidates: File[]) => {
    if (candidates.length === 0) {
      setFiles([]);
      setValidationMessage(null);
      return;
    }
    const validFiles: File[] = [];
    const invalidMessages: string[] = [];
    candidates.forEach((candidate) => {
      const validation = validateAudioFile(candidate);
      if (validation.valid) validFiles.push(candidate);
      else invalidMessages.push(`${candidate.name}: ${validation.message}`);
    });
    setFiles(validFiles);
    setValidationMessage(invalidMessages.length > 0 ? invalidMessages.join(" ") : null);
  };

  const submit = () => {
    if (files.length === 0) {
      setValidationMessage(
        "Chọn một tệp WAV, MP3 hoặc M4A để bắt đầu.",
      );
      return;
    }
    const normalizedTitle = title.trim();
    onStart(
      files.map((file) => ({
        file,
        ...(files.length === 1 && normalizedTitle !== ""
          ? { title: normalizedTitle }
          : {}),
      })),
    );
    setFiles([]);
    setTitle("");
    setValidationMessage(null);
  };

  return (
    <section className="upload-panel" aria-labelledby="upload-title">
      <div className="section-heading">
        <p className="eyebrow">Tệp nguồn</p>
        <h2 id="upload-title">Tạo bản ghi mới</h2>
        <p>
          Chọn âm thanh thực tế. VietMeet sẽ tạo công việc và cập nhật tiến độ
          từ máy chủ.
        </p>
      </div>

      <div className="field">
        <span className="field-label">Âm thanh</span>
        <label
          className={`file-picker ${files.length > 0 ? "file-picker--selected" : ""} ${isDragging ? "file-picker--dragging" : ""}`}
          htmlFor={fileInputId}
          onDragEnter={(event) => {
            event.preventDefault();
            setIsDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
              setIsDragging(false);
            }
          }}
          onDrop={(event) => {
            event.preventDefault();
            setIsDragging(false);
            chooseFiles(Array.from(event.dataTransfer.files));
          }}
        >
          <span className="file-picker__icon"><UploadIcon /></span>
          <span className="file-picker__action">
            {files.length > 0 ? "Đổi danh sách tệp" : isDragging ? "Thả tệp để chọn" : "Chọn hoặc kéo thả nhiều tệp âm thanh"}
          </span>
          <span className="file-picker__detail">
            {files.length > 0
              ? files.length === 1
                ? `${files[0].name} · ${formatFileSize(files[0].size)}`
                : `${files.length} tệp · ${formatFileSize(files.reduce((total, file) => total + file.size, 0))}`
              : `WAV, MP3 hoặc M4A · tối đa ${formatFileSize(MAX_AUDIO_FILE_BYTES)}`}
          </span>
        </label>
        <input
          className="visually-hidden"
          id={fileInputId}
          type="file"
          multiple
          accept=".wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4,audio/x-m4a"
          onChange={(event) => chooseFiles(Array.from(event.target.files ?? []))}
        />
        {validationMessage ? (
          <p className="field-error" role="alert">
            {validationMessage}
          </p>
        ) : null}
      </div>

      <div className="field">
        <label htmlFor={titleInputId}>Tên cuộc họp</label>
        <input
          id={titleInputId}
          type="text"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Ví dụ: Phỏng vấn ứng viên"
          autoComplete="off"
          disabled={files.length > 1}
        />
        <span className="field-hint">
          {files.length > 1
            ? "Tên riêng chỉ áp dụng khi chọn một tệp; nhiều tệp dùng tên tệp gốc."
            : "Không bắt buộc"}
        </span>
      </div>

      <button
        className="button button--primary button--full"
        type="button"
        onClick={submit}
        disabled={files.length === 0}
      >
        {files.length > 1 ? `Tạo ${files.length} bản ghi` : "Tạo bản ghi"}
      </button>

      <p className="privacy-note">
        Bản MVP này dành cho môi trường cục bộ. Không đưa cổng tải lên hoặc GPU
        ra Internet công cộng.
      </p>
    </section>
  );
}
