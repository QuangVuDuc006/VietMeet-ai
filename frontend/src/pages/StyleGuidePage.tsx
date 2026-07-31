import { navigate } from "../app/navigation";
import { AppShell } from "../components/app-shell/AppShell";
import {
  Button,
  EmptyState,
  ErrorState,
  Progress,
  Skeleton,
  StatusBadge,
} from "../components/ui";

const colors = [
  ["Primary", "var(--color-brand)"],
  ["Secondary", "var(--color-brand-deep)"],
  ["Tertiary", "var(--color-brand-soft)"],
  ["Canvas", "var(--color-canvas)"],
  ["Surface", "var(--color-surface)"],
  ["Danger", "var(--color-danger)"],
] as const;

export function StyleGuidePage() {
  return (
    <AppShell>
      <div className="style-guide-page">
        <header className="page-header">
          <div>
            <p className="eyebrow">Development only</p>
            <h1>VietMeet UI system</h1>
            <p>Token, component và trạng thái dùng chung trong sản phẩm.</p>
          </div>
          <Button variant="secondary" onClick={() => navigate("/")}>
            Về Dashboard
          </Button>
        </header>

        <section className="style-guide-section" aria-labelledby="sg-colors">
          <h2 id="sg-colors">Màu sắc</h2>
          <div className="swatch-grid">
            {colors.map(([name, color]) => (
              <div className="swatch" key={name}>
                <span style={{ background: color }} aria-hidden="true" />
                <strong>{name}</strong>
                <code>{color}</code>
              </div>
            ))}
          </div>
        </section>

        <section className="style-guide-section" aria-labelledby="sg-type">
          <h2 id="sg-type">Typography</h2>
          <div className="type-samples">
            <h1>Heading 1 — Cuộc họp</h1>
            <h2>Heading 2 — Bản ghi và insights</h2>
            <h3>Heading 3 — Người tham gia</h3>
            <p>Body — Nội dung được tối ưu cho việc đọc transcript dài.</p>
            <small>Label — CẬP NHẬT 2 PHÚT TRƯỚC</small>
          </div>
        </section>

        <section className="style-guide-section" aria-labelledby="sg-controls">
          <h2 id="sg-controls">Controls & status</h2>
          <div className="style-guide-row">
            <Button>Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Danger</Button>
            <Button disabled>Disabled</Button>
          </div>
          <div className="style-guide-row">
            <StatusBadge status="pending" />
            <StatusBadge status="processing" />
            <StatusBadge status="completed" />
            <StatusBadge status="failed" />
          </div>
          <label className="ui-field">
            <span>Tên cuộc họp</span>
            <input placeholder="Nhập tên cuộc họp" />
          </label>
          <Progress value={64} label="Tiến độ xử lý" />
        </section>

        <section className="style-guide-section" aria-labelledby="sg-data">
          <h2 id="sg-data">Table & audio controls</h2>
          <div className="style-table-row">
            <strong>Họp chiến lược Q4</strong>
            <StatusBadge status="processing" />
            <span>45:12</span>
            <Progress value={72} label="Tiến độ" />
          </div>
          <div className="audio-control-sample" aria-label="Mẫu audio controls">
            <Button aria-label="Phát audio">Phát</Button>
            <Progress value={38} label="Vị trí phát" />
            <span className="tabular-numbers">08:45 / 45:12</span>
          </div>
        </section>

        <section className="style-guide-section" aria-labelledby="sg-states">
          <h2 id="sg-states">Loading, empty & error</h2>
          <div className="state-showcase">
            <div className="state-showcase__card" aria-label="Loading state">
              <Skeleton width="55%" height="18px" />
              <Skeleton width="100%" height="12px" />
              <Skeleton width="78%" height="12px" />
            </div>
            <EmptyState title="Chưa có dữ liệu" description="Tải audio để bắt đầu." />
            <ErrorState title="Không thể tải dữ liệu" message="Kiểm tra kết nối và thử lại." />
          </div>
        </section>
      </div>
    </AppShell>
  );
}
