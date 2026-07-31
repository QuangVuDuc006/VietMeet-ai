import { navigate } from "../app/navigation";
import { UploadPanel } from "../components/UploadPanel";
import { UploadQueuePanel } from "../components/UploadQueuePanel";
import { Button } from "../components/ui";
import type {
  UploadQueueInput,
  UploadQueueItem,
} from "../hooks/useUploadQueue";

export interface NewRecordingPageProps {
  items: UploadQueueItem[];
  onEnqueue: (inputs: UploadQueueInput[]) => void;
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onRemove: (id: string) => void;
}

export function NewRecordingPage({
  items,
  onEnqueue,
  onCancel,
  onRetry,
  onRemove,
}: NewRecordingPageProps) {
  return (
    <div className="dashboard-page new-recording-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Tạo công việc chuyển lời nói</p>
          <h1 tabIndex={-1}>Tạo bản ghi mới</h1>
          <p>
            Tải audio lên dịch vụ local và theo dõi tiến độ mà không rời
            workspace.
          </p>
        </div>
        <Button variant="secondary" onClick={() => navigate("/recordings")}>
          Hủy và quay lại
        </Button>
      </header>

      <div className="new-recording-layout">
        <UploadPanel onStart={onEnqueue} />
        <aside
          className="upload-contract-card"
          aria-labelledby="upload-contract-title"
        >
          <p className="eyebrow">Cấu hình hiện tại</p>
          <h2 id="upload-contract-title">Xử lý tiếng Việt</h2>
          <dl>
            <div>
              <dt>Ngôn ngữ</dt>
              <dd>Tiếng Việt (vi)</dd>
            </div>
            <div>
              <dt>Speaker diarization</dt>
              <dd>Backend chưa hỗ trợ</dd>
            </div>
            <div>
              <dt>AI summary</dt>
              <dd>Backend chưa hỗ trợ</dd>
            </div>
          </dl>
          <p>Chỉ các tùy chọn được API hỗ trợ mới xuất hiện trong biểu mẫu.</p>
        </aside>
      </div>

      <UploadQueuePanel
        items={items}
        onCancel={onCancel}
        onRetry={onRetry}
        onRemove={onRemove}
        onOpenProcessing={() => navigate("/processing")}
      />
    </div>
  );
}
