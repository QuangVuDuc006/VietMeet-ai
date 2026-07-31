import {
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
} from "react";

import { IconButton } from "../../components/ui";

export interface TranscriptSearchProps {
  query: string;
  resultCount: number;
  selectedMatchIndex: number | null;
  onQueryChange: (query: string) => void;
  onNext: () => void;
  onPrevious: () => void;
  onClear: () => void;
  onInteraction: () => void;
}

function PreviousIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="m7 15 5-5 5 5" />
    </svg>
  );
}

function NextIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="m7 9 5 5 5-5" />
    </svg>
  );
}

function ClearIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="m7 7 10 10M17 7 7 17" />
    </svg>
  );
}

export function TranscriptSearch({
  query,
  resultCount,
  selectedMatchIndex,
  onQueryChange,
  onNext,
  onPrevious,
  onClear,
  onInteraction,
}: TranscriptSearchProps) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [announcement, setAnnouncement] = useState("");
  const hasQuery = query.trim().length > 0;
  const hasInputValue = query.length > 0;
  const hasMatches = resultCount > 0;
  const selectedPosition =
    selectedMatchIndex === null ? null : selectedMatchIndex + 1;
  const resultPosition =
    hasQuery && hasMatches && selectedPosition !== null
      ? `${selectedPosition} / ${resultCount}`
      : null;

  useEffect(() => {
    if (!hasQuery) {
      setAnnouncement("");
      return;
    }

    const timeout = window.setTimeout(() => {
      setAnnouncement(
        resultPosition && selectedPosition !== null
          ? `Kết quả ${selectedPosition} trên ${resultCount}.`
          : "Không tìm thấy kết quả trong bản ghi.",
      );
    }, 350);

    return () => window.clearTimeout(timeout);
  }, [
    hasQuery,
    resultCount,
    resultPosition,
    selectedPosition,
  ]);

  const restoreInputFocus = () => {
    inputRef.current?.focus({ preventScroll: true });
  };

  const handleChange = (event: ChangeEvent<HTMLInputElement>) => {
    onInteraction();
    onQueryChange(event.currentTarget.value);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault();
      onInteraction();
      if (event.shiftKey) {
        onPrevious();
      } else {
        onNext();
      }
      return;
    }

    if (event.key === "Escape") {
      event.preventDefault();
      onInteraction();
      onClear();
    }
  };

  const handlePrevious = () => {
    onInteraction();
    onPrevious();
    restoreInputFocus();
  };

  const handleNext = () => {
    onInteraction();
    onNext();
    restoreInputFocus();
  };

  const handleClear = () => {
    onInteraction();
    onClear();
    restoreInputFocus();
  };

  return (
    <div className="transcript-search" role="search">
      <div className="transcript-search__row">
        <div className="transcript-search__field">
          <label htmlFor={inputId}>Tìm trong bản ghi</label>
          <input
            ref={inputRef}
            id={inputId}
            type="search"
            value={query}
            placeholder="Nhập từ hoặc cụm từ"
            autoComplete="off"
            aria-keyshortcuts="Enter Shift+Enter Escape"
            onFocus={onInteraction}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
          />
        </div>

        {resultPosition ? (
          <span
            className="transcript-search__count"
            aria-label={`Kết quả ${selectedPosition} trên ${resultCount}`}
          >
            {resultPosition}
          </span>
        ) : null}

        <div className="transcript-search__actions">
          <IconButton
            label="Kết quả trước"
            variant="secondary"
            disabled={!hasMatches}
            onClick={handlePrevious}
          >
            <PreviousIcon />
          </IconButton>
          <IconButton
            label="Kết quả tiếp theo"
            variant="secondary"
            disabled={!hasMatches}
            onClick={handleNext}
          >
            <NextIcon />
          </IconButton>
          <IconButton
            label="Xóa tìm kiếm"
            variant="ghost"
            disabled={!hasInputValue}
            onClick={handleClear}
          >
            <ClearIcon />
          </IconButton>
        </div>
      </div>

      {hasQuery && !hasMatches ? (
        <p className="transcript-search__no-results">
          Không tìm thấy kết quả. Thử từ hoặc cụm từ khác.
        </p>
      ) : null}

      <span
        className="visually-hidden"
        aria-live="polite"
        aria-atomic="true"
      >
        {announcement}
      </span>
    </div>
  );
}
