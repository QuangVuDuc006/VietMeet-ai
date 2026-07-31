import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  downloadTranscriptExport,
} from "../../api/client";
import { Button } from "../../components/ui";
import type { TranscriptExportFormat } from "../../types/api";

const FORMAT_LABELS: Record<TranscriptExportFormat, string> = {
  txt: "TXT",
  srt: "SRT",
  json: "JSON",
};

export interface TranscriptExportActionProps {
  meetingId: string;
  isAvailable: boolean;
}

type ExportStatus = "idle" | "loading" | "success" | "error";

export function TranscriptExportAction({
  meetingId,
  isAvailable,
}: TranscriptExportActionProps) {
  const [format, setFormat] = useState<TranscriptExportFormat>("txt");
  const [status, setStatus] = useState<ExportStatus>("idle");
  const [message, setMessage] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
    },
    [],
  );

  const handleExport = async () => {
    if (!isAvailable || status === "loading") {
      return;
    }

    const controller = new AbortController();
    controllerRef.current = controller;
    setStatus("loading");
    setMessage("Đang chuẩn bị bản ghi…");

    try {
      const download = await downloadTranscriptExport(
        meetingId,
        format,
        controller.signal,
      );
      const objectUrl = URL.createObjectURL(download.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = download.filename;
      anchor.style.display = "none";
      document.body.appendChild(anchor);
      try {
        anchor.click();
      } finally {
        anchor.remove();
        URL.revokeObjectURL(objectUrl);
      }
      setStatus("success");
      setMessage(`Đã tải bản ghi ${FORMAT_LABELS[format]}.`);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        return;
      }
      setStatus("error");
      setMessage(
        error instanceof ApiError
          ? error.message
          : "Không thể xuất bản ghi. Vui lòng thử lại.",
      );
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  };

  const statusId = `transcript-export-status-${meetingId}`;
  const helperId = `transcript-export-helper-${meetingId}`;
  const isLoading = status === "loading";

  return (
    <div className="transcript-export">
      <div className="transcript-export__controls">
        <div className="transcript-export__field">
          <label
            id={`transcript-export-label-${meetingId}`}
            htmlFor={`transcript-export-format-${meetingId}`}
          >
            Định dạng xuất
          </label>
          <select
            id={`transcript-export-format-${meetingId}`}
            value={format}
            onChange={(event) => {
              setFormat(event.target.value as TranscriptExportFormat);
              setStatus("idle");
              setMessage(null);
            }}
            disabled={isLoading}
            aria-describedby={!isAvailable ? helperId : undefined}
          >
            <option value="txt">TXT — bản dễ đọc</option>
            <option value="srt">SRT — phụ đề có timestamp</option>
            <option value="json">JSON — dữ liệu có cấu trúc</option>
          </select>
        </div>
        <Button
          variant="secondary"
          onClick={() => void handleExport()}
          disabled={!isAvailable}
          isLoading={isLoading}
          loadingLabel="Đang chuẩn bị…"
          aria-describedby={statusId}
        >
          Xuất bản ghi
        </Button>
      </div>
      {!isAvailable ? (
        <p id={helperId} className="transcript-export__helper">
          Bản ghi sẽ sẵn sàng để xuất khi có transcript đã hoàn tất.
        </p>
      ) : null}
      <p
        id={statusId}
        className={`transcript-export__status transcript-export__status--${status}`}
        aria-live="polite"
        role={status === "error" ? "alert" : undefined}
      >
        {message}
      </p>
    </div>
  );
}
