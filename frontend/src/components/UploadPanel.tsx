import { useId, useState } from "react";

import { formatFileSize, validateAudioFile } from "../utils/fileValidation";

interface UploadPanelProps {
  isBusy: boolean;
  isUploading: boolean;
  onCancelUpload: () => void;
  onStart: (file: File, title?: string) => void;
}

export function UploadPanel({
  isBusy,
  isUploading,
  onCancelUpload,
  onStart,
}: UploadPanelProps) {
  const fileInputId = useId();
  const titleInputId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [validationMessage, setValidationMessage] = useState<string | null>(
    null,
  );

  const chooseFile = (candidate: File | null) => {
    if (!candidate) {
      setFile(null);
      setValidationMessage(null);
      return;
    }
    const validation = validateAudioFile(candidate);
    if (!validation.valid) {
      setFile(null);
      setValidationMessage(validation.message);
      return;
    }
    setFile(candidate);
    setValidationMessage(null);
  };

  const submit = () => {
    if (!file) {
      setValidationMessage(
        "Chọn một tệp WAV, MP3 hoặc M4A để bắt đầu.",
      );
      return;
    }
    const normalizedTitle = title.trim();
    onStart(file, normalizedTitle === "" ? undefined : normalizedTitle);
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
        <label htmlFor={titleInputId}>Tên cuộc họp</label>
        <input
          id={titleInputId}
          type="text"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Ví dụ: Phỏng vấn ứng viên"
          autoComplete="off"
          disabled={isBusy}
        />
        <span className="field-hint">Không bắt buộc</span>
      </div>

      <div className="field">
        <span className="field-label">Âm thanh</span>
        <label
          className={`file-picker ${file ? "file-picker--selected" : ""}`}
          htmlFor={fileInputId}
        >
          <span className="file-picker__action">
            {file ? "Đổi tệp" : "Chọn tệp âm thanh"}
          </span>
          <span className="file-picker__detail">
            {file
              ? `${file.name} · ${formatFileSize(file.size)}`
              : "WAV, MP3 hoặc M4A"}
          </span>
        </label>
        <input
          className="visually-hidden"
          id={fileInputId}
          type="file"
          accept=".wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4,audio/x-m4a"
          onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
          disabled={isBusy}
        />
        {validationMessage ? (
          <p className="field-error" role="alert">
            {validationMessage}
          </p>
        ) : null}
      </div>

      {isUploading ? (
        <button
          className="button button--secondary button--full"
          type="button"
          onClick={onCancelUpload}
        >
          Hủy tải lên
        </button>
      ) : (
        <button
          className="button button--primary button--full"
          type="button"
          onClick={submit}
          disabled={isBusy || !file}
        >
          Tạo bản ghi
        </button>
      )}

      <p className="privacy-note">
        Bản MVP này dành cho môi trường cục bộ. Không đưa cổng tải lên hoặc GPU
        ra Internet công cộng.
      </p>
    </section>
  );
}
