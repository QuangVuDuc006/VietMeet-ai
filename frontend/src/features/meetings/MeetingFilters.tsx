import { useEffect, useId, useRef, useState } from "react";

import type { MeetingSort, MeetingStatusFilter } from "./meetingQuery";

const FILTERS: ReadonlyArray<{ value: MeetingStatusFilter; label: string }> = [
  { value: "all", label: "Tất cả" },
  { value: "pending", label: "Đang chờ" },
  { value: "processing", label: "Đang xử lý" },
  { value: "completed", label: "Hoàn tất" },
  { value: "failed", label: "Thất bại" },
];

const SORT_OPTIONS: ReadonlyArray<{ value: MeetingSort; label: string }> = [
  { value: "newest", label: "Mới nhất" },
  { value: "oldest", label: "Cũ nhất" },
  { value: "duration-asc", label: "Thời lượng tăng dần" },
  { value: "duration-desc", label: "Thời lượng giảm dần" },
];

export interface MeetingFiltersProps {
  search: string;
  status: MeetingStatusFilter;
  sort: MeetingSort;
  isSearchPending?: boolean;
  counts: Partial<Record<MeetingStatusFilter, number>>;
  onSearchChange: (value: string) => void;
  onStatusChange: (value: MeetingStatusFilter) => void;
  onSortChange: (value: MeetingSort) => void;
  onClear: () => void;
}

function CloseIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17" /></svg>;
}

function FilterIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M7 12h10m-7 6h4" /></svg>;
}

export function MeetingFilters({
  search,
  status,
  sort,
  isSearchPending = false,
  counts,
  onSearchChange,
  onStatusChange,
  onSortChange,
  onClear,
}: MeetingFiltersProps) {
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const panelId = useId();
  const searchInputRef = useRef<HTMLInputElement>(null);
  const hasActiveFilter = Boolean(search.trim()) || status !== "all" || sort !== "newest";
  const activeStructuredFilterCount = Number(status !== "all") + Number(sort !== "newest");

  useEffect(() => {
    if (!isMobileOpen) {
      return;
    }
    const closeWithEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsMobileOpen(false);
      }
    };
    document.addEventListener("keydown", closeWithEscape);
    return () => document.removeEventListener("keydown", closeWithEscape);
  }, [isMobileOpen]);

  return (
    <section className="meeting-toolbar" aria-label="Tìm kiếm, lọc và sắp xếp cuộc họp">
      <label className="meeting-search" aria-busy={isSearchPending || undefined}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6" /><path d="m16 16 4 4" /></svg>
        <span className="visually-hidden">Tìm kiếm theo tên cuộc họp hoặc tên tệp</span>
        <input
          ref={searchInputRef}
          type="search"
          value={search}
          placeholder="Tìm theo tên hoặc tệp…"
          autoComplete="off"
          onChange={(event) => onSearchChange(event.currentTarget.value)}
        />
        {search ? (
          <button
            className="meeting-search__clear"
            type="button"
            aria-label="Xóa nội dung tìm kiếm"
            onClick={() => {
              onSearchChange("");
              searchInputRef.current?.focus();
            }}
          >
            <CloseIcon />
          </button>
        ) : null}
        {isSearchPending ? <span className="meeting-search__pending" aria-label="Đang cập nhật kết quả" /> : null}
      </label>

      <button
        className="meeting-toolbar__mobile-filter"
        type="button"
        aria-expanded={isMobileOpen}
        aria-controls={panelId}
        onClick={() => setIsMobileOpen(true)}
      >
        <FilterIcon />
        Bộ lọc
        {activeStructuredFilterCount > 0 ? <span aria-label={`Đang áp dụng ${activeStructuredFilterCount} bộ lọc`}>{activeStructuredFilterCount}</span> : null}
      </button>

      {isMobileOpen ? (
        <button
          className="meeting-toolbar__scrim"
          type="button"
          aria-label="Đóng bộ lọc"
          onClick={() => setIsMobileOpen(false)}
        />
      ) : null}

      <div
        id={panelId}
        className={`meeting-toolbar__controls ${isMobileOpen ? "meeting-toolbar__controls--open" : ""}`}
      >
        <div className="meeting-toolbar__sheet-header">
          <strong>Lọc cuộc họp</strong>
          <button type="button" aria-label="Đóng bộ lọc" onClick={() => setIsMobileOpen(false)}>
            <CloseIcon />
          </button>
        </div>

        <div className="meeting-filter-tabs" role="group" aria-label="Lọc theo trạng thái">
          {FILTERS.map((filter) => (
            <button
              key={filter.value}
              type="button"
              aria-pressed={status === filter.value}
              onClick={() => onStatusChange(filter.value)}
            >
              <span>{filter.label}</span>
              <small>{counts[filter.value] ?? 0}</small>
            </button>
          ))}
        </div>

        <label className="meeting-sort">
          <span>Sắp xếp</span>
          <select value={sort} onChange={(event) => onSortChange(event.currentTarget.value as MeetingSort)}>
            {SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </label>

        {hasActiveFilter ? (
          <button className="meeting-toolbar__clear" type="button" onClick={onClear}>
            Xóa bộ lọc
          </button>
        ) : null}
      </div>
    </section>
  );
}
