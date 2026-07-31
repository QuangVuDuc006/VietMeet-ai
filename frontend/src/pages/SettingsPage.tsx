import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui";
import type { ServiceHealth } from "../hooks/useServiceHealth";

export function SettingsPage({
  serviceStatus,
  onCheckService,
}: {
  serviceStatus: ServiceHealth;
  onCheckService: () => void;
}) {
  const serviceCopy =
    serviceStatus === "online"
      ? "Đã kết nối"
      : serviceStatus === "offline"
        ? "Không thể kết nối"
        : "Đang kiểm tra";

  return (
    <div className="dashboard-page settings-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Hệ thống</p>
          <h1 tabIndex={-1}>Cài đặt</h1>
          <p>
            Chỉ hiển thị những lựa chọn đang có tác dụng trong phiên bản local
            MVP.
          </p>
        </div>
      </header>

      <div className="settings-sections">
        <section aria-labelledby="appearance-settings-title">
          <div>
            <p className="eyebrow">Appearance</p>
            <h2 id="appearance-settings-title">Giao diện</h2>
            <p>
              Chọn giao diện sáng hoặc tối. Lựa chọn được lưu trên thiết bị này.
            </p>
          </div>
          <ThemeToggle />
        </section>

        <section aria-labelledby="service-settings-title">
          <div>
            <p className="eyebrow">Local service</p>
            <h2 id="service-settings-title">Kết nối backend</h2>
            <p>Kiểm tra trực tiếp endpoint health của dịch vụ VietMeet.</p>
          </div>
          <div className="settings-service-status">
            <span
              className={`service-pill service-pill--${serviceStatus}`}
              role="status"
            >
              {serviceCopy}
            </span>
            <Button
              variant="secondary"
              onClick={onCheckService}
              disabled={serviceStatus === "checking"}
            >
              Kiểm tra lại
            </Button>
          </div>
        </section>

        <section aria-labelledby="transcription-settings-title">
          <div>
            <p className="eyebrow">Transcription</p>
            <h2 id="transcription-settings-title">Cấu hình đang hoạt động</h2>
            <p>
              Các giá trị này do backend quyết định và hiện chưa có API để thay
              đổi từ frontend.
            </p>
          </div>
          <dl className="settings-facts">
            <div>
              <dt>Ngôn ngữ</dt>
              <dd>Tiếng Việt (vi)</dd>
            </div>
            <div>
              <dt>Speaker diarization</dt>
              <dd>Chưa hỗ trợ</dd>
            </div>
            <div>
              <dt>AI Summary</dt>
              <dd>Chưa hỗ trợ</dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  );
}
