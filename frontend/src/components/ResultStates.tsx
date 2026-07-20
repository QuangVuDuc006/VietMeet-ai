export function InitialState() {
  return (
    <section className="initial-state" aria-labelledby="initial-title">
      <p className="eyebrow">Sẵn sàng</p>
      <h2 id="initial-title">Bản ghi sẽ xuất hiện tại đây</h2>
      <p>
        Tải một tệp âm thanh để theo dõi từng giai đoạn xử lý và xem nội dung có
        mốc thời gian.
      </p>
      <div className="flow-steps" aria-label="Quy trình VietMeet">
        <span>01 Chọn âm thanh</span>
        <span>02 Theo dõi tiến độ</span>
        <span>03 Nghe và đọc</span>
      </div>
    </section>
  );
}

export function TranscriptLoadingState() {
  return (
    <section
      className="loading-state"
      aria-labelledby="loading-title"
      aria-busy="true"
    >
      <p className="eyebrow">Công việc hoàn tất</p>
      <h2 id="loading-title">Đang tải bản ghi</h2>
      <p>VietMeet đang lấy các phân đoạn đã lưu từ máy chủ.</p>
      <div className="skeleton-lines" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
    </section>
  );
}

interface FailedStateProps {
  message: string;
  onRetry: () => void;
  onReset: () => void;
}

export function FailedState({
  message,
  onRetry,
  onReset,
}: FailedStateProps) {
  return (
    <section className="failed-state" aria-labelledby="failed-title">
      <p className="eyebrow">Cần kiểm tra</p>
      <h2 id="failed-title">Chưa thể hoàn tất</h2>
      <p role="alert">{message}</p>
      <div className="button-row">
        <button
          type="button"
          className="button button--primary"
          onClick={onRetry}
        >
          Thử lại
        </button>
        <button
          type="button"
          className="button button--secondary"
          onClick={onReset}
        >
          Chọn công việc mới
        </button>
      </div>
    </section>
  );
}
