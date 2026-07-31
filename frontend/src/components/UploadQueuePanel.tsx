import { formatFileSize } from "../utils/fileValidation";
import type { UploadQueueItem } from "../hooks/useUploadQueue";
import { Button, Progress } from "./ui";

export interface UploadQueuePanelProps {
  items: UploadQueueItem[];
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onRemove: (id: string) => void;
  onOpenProcessing: () => void;
}

const STATUS_LABELS: Record<UploadQueueItem["status"], string> = {
  waiting: "Đang chờ tải lên",
  uploading: "Đang tải lên",
  queued: "Đã vào hàng đợi xử lý",
  failed: "Tải lên thất bại",
  cancelled: "Đã hủy tải lên",
};

export function UploadQueuePanel({
  items,
  onCancel,
  onRetry,
  onRemove,
  onOpenProcessing,
}: UploadQueuePanelProps) {
  if (items.length === 0) {
    return (
      <section className="upload-queue upload-queue--empty" aria-labelledby="upload-queue-title">
        <p className="eyebrow">Hàng đợi tải lên</p>
        <h2 id="upload-queue-title">Có thể gửi nhiều cuộc họp cùng lúc</h2>
        <p>VietMeet tải tối đa hai tệp song song. Các tệp còn lại sẽ chờ và tự tiếp tục.</p>
      </section>
    );
  }

  return (
    <section className="upload-queue" aria-labelledby="upload-queue-title">
      <div className="upload-queue__header">
        <div>
          <p className="eyebrow">Hàng đợi tải lên</p>
          <h2 id="upload-queue-title">{items.length} tệp trong phiên này</h2>
        </div>
        {items.some((item) => item.status === "queued") ? (
          <Button variant="secondary" onClick={onOpenProcessing}>Xem đang xử lý</Button>
        ) : null}
      </div>
      <ol className="upload-queue__list" aria-live="polite">
        {items.map((item) => (
          <li key={item.id} className={`upload-queue__item upload-queue__item--${item.status}`}>
            <div className="upload-queue__identity">
              <strong title={item.fileName}>{item.fileName}</strong>
              <span>{formatFileSize(item.fileSize)} · {STATUS_LABELS[item.status]}</span>
            </div>
            {item.status === "waiting" || item.status === "uploading" ? (
              <Progress value={item.progress} label={`Tiến độ tải ${item.fileName}`} showValue />
            ) : null}
            {item.error ? <p className="upload-queue__error" role="alert">{item.error}</p> : null}
            <div className="upload-queue__actions">
              {item.status === "waiting" || item.status === "uploading" ? (
                <Button variant="ghost" onClick={() => onCancel(item.id)}>Hủy</Button>
              ) : null}
              {item.status === "failed" || item.status === "cancelled" ? (
                <Button variant="secondary" onClick={() => onRetry(item.id)}>Thử lại</Button>
              ) : null}
              {item.status === "queued" || item.status === "cancelled" ? (
                <Button variant="ghost" onClick={() => onRemove(item.id)}>Ẩn</Button>
              ) : null}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
