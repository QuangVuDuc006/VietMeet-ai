import { IconButton } from "../../components/ui";

export interface MeetingPaginationProps {
  page: number;
  pageCount: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
}

function Arrow({ direction }: { direction: "left" | "right" }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d={direction === "left" ? "m15 18-6-6 6-6" : "m9 18 6-6-6-6"} /></svg>;
}

function visiblePages(page: number, pageCount: number): number[] {
  const start = Math.max(1, Math.min(page - 1, pageCount - 2));
  const end = Math.min(pageCount, start + 2);
  return Array.from({ length: end - start + 1 }, (_, index) => start + index);
}

export function MeetingPagination({
  page,
  pageCount,
  pageSize,
  total,
  onPageChange,
}: MeetingPaginationProps) {
  if (total === 0) {
    return null;
  }
  const firstItem = (page - 1) * pageSize + 1;
  const lastItem = Math.min(page * pageSize, total);

  return (
    <nav className="meeting-pagination" aria-label="Phân trang cuộc họp">
      <span><strong>{firstItem}–{lastItem}</strong> trong {total} cuộc họp</span>
      <div>
        <IconButton label="Trang trước" variant="secondary" disabled={page <= 1} onClick={() => onPageChange(page - 1)}><Arrow direction="left" /></IconButton>
        <div className="meeting-pagination__pages" aria-label={`Trang ${page} trên ${pageCount}`}>
          {visiblePages(page, pageCount).map((pageNumber) => (
            <button
              key={pageNumber}
              type="button"
              aria-label={`Trang ${pageNumber}`}
              aria-current={pageNumber === page ? "page" : undefined}
              onClick={() => onPageChange(pageNumber)}
            >
              {pageNumber}
            </button>
          ))}
        </div>
        <IconButton label="Trang tiếp theo" variant="secondary" disabled={page >= pageCount} onClick={() => onPageChange(page + 1)}><Arrow direction="right" /></IconButton>
      </div>
    </nav>
  );
}
