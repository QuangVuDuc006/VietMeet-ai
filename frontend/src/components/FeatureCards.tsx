function ShieldIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5 6v5c0 4.6 2.8 8.2 7 10 4.2-1.8 7-5.4 7-10V6Zm-3 9 2 2 4-5" /></svg>;
}

function SparkIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 1.5 4.5L18 9l-4.5 1.5L12 15l-1.5-4.5L6 9l4.5-1.5ZM18 15l.8 2.2L21 18l-2.2.8L18 21l-.8-2.2L15 18l2.2-.8Z" /></svg>;
}

export function FeatureCards() {
  return (
    <section className="feature-cards" aria-label="Giá trị của VietMeet AI">
      <article className="feature-card feature-card--primary">
        <span><ShieldIcon /></span>
        <div><p className="eyebrow">Local-first</p><h2>Bảo mật tuyệt đối</h2><p>Tệp âm thanh và bản ghi được xử lý trong môi trường cục bộ của bạn.</p></div>
      </article>
      <article className="feature-card">
        <span><SparkIcon /></span>
        <div><p className="eyebrow">Cần API bổ sung</p><h2>Tự động hóa báo cáo</h2><p>Summary, action items và AI insights sẽ xuất hiện khi backend cung cấp dữ liệu thật.</p><span className="feature-card__availability">Chưa khả dụng trong Local MVP</span></div>
      </article>
    </section>
  );
}
