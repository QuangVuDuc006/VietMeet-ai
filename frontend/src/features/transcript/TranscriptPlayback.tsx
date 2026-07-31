import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
} from "react";

import type {
  TranscriptResponse,
  TranscriptSegment,
} from "../../types/api";
import { Button } from "../../components/ui";
import { MeetingAudioPlayer } from "../audio-player/MeetingAudioPlayer";
import { formatTimestamp } from "../../utils/formatTime";
import { TranscriptSearch } from "./TranscriptSearch";
import { TranscriptSegmentEditor } from "./TranscriptSegmentEditor";
import type { TranscriptSearchMatch } from "./transcriptSearchLogic";
import { useTranscriptSearch } from "./useTranscriptSearch";

const EMPTY_TRANSCRIPT_SEGMENTS: readonly TranscriptSegment[] = [];

export interface TranscriptPlaybackProps {
  audioUrl: string | null;
  fileName: string | null;
  transcript: TranscriptResponse | null;
  enableSearch?: boolean;
  onUpdateSegment?: (
    segmentId: string,
    text: string,
  ) => Promise<TranscriptSegment>;
  onAudioError?: () => void;
  onAudioReady?: () => void;
  durationSeconds?: number | null;
}

function preferredScrollBehavior(): ScrollBehavior {
  const prefersReducedMotion =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return prefersReducedMotion ? "auto" : "smooth";
}

export function TranscriptPlayback({
  audioUrl,
  fileName,
  transcript,
  enableSearch = false,
  onUpdateSegment,
  onAudioError,
  onAudioReady,
  durationSeconds,
}: TranscriptPlaybackProps) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const segmentRefs = useRef(new Map<number, HTMLElement>());
  const editButtonRefs = useRef(new Map<string, HTMLButtonElement>());
  const matchRefs = useRef(new Map<number, HTMLElement>());
  const shouldAutoScrollRef = useRef(true);
  const [activeSequenceNumber, setActiveSequenceNumber] = useState<
    number | null
  >(null);
  const [editingSegmentId, setEditingSegmentId] = useState<string | null>(
    null,
  );
  const [savedSegmentId, setSavedSegmentId] = useState<string | null>(null);
  const segments = transcript?.segments ?? EMPTY_TRANSCRIPT_SEGMENTS;
  const {
    query,
    matches,
    selectedMatchIndex,
    setQuery,
    clear: clearSearch,
    selectNext,
    selectPrevious,
    selectMatch,
  } = useTranscriptSearch(segments);
  const matchesBySegment = useMemo(() => {
    const groupedMatches = new Map<number, TranscriptSearchMatch[]>();
    matches.forEach((match) => {
      const segmentMatches = groupedMatches.get(match.segmentIndex) ?? [];
      segmentMatches.push(match);
      groupedMatches.set(match.segmentIndex, segmentMatches);
    });
    return groupedMatches;
  }, [matches]);

  useEffect(() => {
    setActiveSequenceNumber(null);
    shouldAutoScrollRef.current = true;
    segmentRefs.current.clear();
    editButtonRefs.current.clear();
    matchRefs.current.clear();
    setEditingSegmentId(null);
    setSavedSegmentId(null);
    clearSearch();
  }, [clearSearch, transcript?.meeting_id]);

  useEffect(() => {
    if (
      activeSequenceNumber === null ||
      !shouldAutoScrollRef.current
    ) {
      return;
    }

    const activeSegment = segmentRefs.current.get(activeSequenceNumber);
    if (!activeSegment) {
      return;
    }

    activeSegment.scrollIntoView?.({
      block: "nearest",
      behavior: preferredScrollBehavior(),
    });
  }, [activeSequenceNumber]);

  const updateActiveSegment = (seconds: number) => {
    if (!transcript) {
      setActiveSequenceNumber(null);
      return;
    }

    let low = 0;
    let high = transcript.segments.length - 1;
    let active: number | null = null;

    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      const segment = transcript.segments[middle];
      if (seconds < segment.start_time) {
        high = middle - 1;
      } else if (seconds >= segment.end_time) {
        low = middle + 1;
      } else {
        active = segment.sequence_number;
        break;
      }
    }
    setActiveSequenceNumber(active);
  };

  const markManualInteraction = () => {
    shouldAutoScrollRef.current = false;
  };

  const seekTo = (seconds: number) => {
    if (!audioRef.current) {
      return;
    }
    audioRef.current.currentTime = seconds;
    updateActiveSegment(seconds);
  };

  const navigateToMatch = (match: TranscriptSearchMatch) => {
    markManualInteraction();
    seekTo(match.startTime);
    const matchElement =
      matchRefs.current.get(match.matchIndex) ??
      segmentRefs.current.get(match.segmentSequenceNumber);
    matchElement?.scrollIntoView?.({
      block: "nearest",
      behavior: preferredScrollBehavior(),
    });
  };

  const restoreEditButtonFocus = (segmentId: string) => {
    window.setTimeout(() => {
      editButtonRefs.current.get(segmentId)?.focus();
    }, 0);
  };

  const closeEditor = (segmentId: string) => {
    setEditingSegmentId(null);
    restoreEditButtonFocus(segmentId);
  };

  const goToNextMatch = () => {
    const match = selectNext();
    if (match) {
      navigateToMatch(match);
    }
  };

  const goToPreviousMatch = () => {
    const match = selectPrevious();
    if (match) {
      navigateToMatch(match);
    }
  };

  const handleSegmentClick = (
    event: ReactMouseEvent<HTMLButtonElement>,
    startTime: number,
  ) => {
    const matchElement =
      event.target instanceof Element
        ? event.target.closest<HTMLElement>(
            "[data-transcript-match-index]",
          )
        : null;
    const matchIndex = Number(
      matchElement?.dataset.transcriptMatchIndex,
    );
    if (matchElement && Number.isInteger(matchIndex)) {
      const match = selectMatch(matchIndex);
      if (match) {
        navigateToMatch(match);
        return;
      }
    }

    seekTo(startTime);
  };

  const renderSegmentText = (
    text: string,
    segmentMatches: TranscriptSearchMatch[],
  ): ReactNode => {
    if (segmentMatches.length === 0) {
      return text;
    }

    const parts: ReactNode[] = [];
    let cursor = 0;

    segmentMatches.forEach((match) => {
      if (match.start > cursor) {
        parts.push(
          <span key={`text-${match.matchIndex}`}>
            {text.slice(cursor, match.start)}
          </span>,
        );
      }

      const isSelected = match.matchIndex === selectedMatchIndex;
      parts.push(
        <mark
          key={`match-${match.matchIndex}`}
          ref={(element) => {
            if (element) {
              matchRefs.current.set(match.matchIndex, element);
            } else {
              matchRefs.current.delete(match.matchIndex);
            }
          }}
          className={
            isSelected
              ? "transcript-match transcript-match--selected"
              : "transcript-match"
          }
          data-transcript-match-index={match.matchIndex}
          aria-label={
            isSelected
              ? `Kết quả tìm kiếm hiện tại: ${text.slice(
                  match.start,
                  match.end,
                )}`
              : undefined
          }
        >
          {text.slice(match.start, match.end)}
        </mark>,
      );
      cursor = match.end;
    });

    if (cursor < text.length) {
      parts.push(
        <span key="text-end">{text.slice(cursor)}</span>,
      );
    }

    return parts;
  };

  return (
    <>
      {audioUrl ? (
        <MeetingAudioPlayer
          audioRef={audioRef}
          audioUrl={audioUrl}
          fileName={fileName ?? "Âm thanh cuộc họp"}
          fallbackDuration={durationSeconds}
          onAudioReady={onAudioReady}
          onAudioError={onAudioError}
          onTimeUpdate={updateActiveSegment}
        />
      ) : null}

      {enableSearch && transcript && transcript.segments.length > 0 ? (
        <TranscriptSearch
          query={query}
          resultCount={matches.length}
          selectedMatchIndex={selectedMatchIndex}
          onQueryChange={setQuery}
          onNext={goToNextMatch}
          onPrevious={goToPreviousMatch}
          onClear={clearSearch}
          onInteraction={markManualInteraction}
        />
      ) : null}

      {transcript?.segments.length === 0 ? (
        <div className="no-speech-state" role="status">
          <h3>Không phát hiện lời nói</h3>
          <p>
            Công việc đã hoàn tất nhưng không có phân đoạn lời nói để hiển thị.
            Bạn vẫn có thể nghe lại tệp âm thanh bằng trình phát ở trên.
          </p>
        </div>
      ) : null}

      {transcript && transcript.segments.length > 0 ? (
        <ol
          className="transcript-list"
          aria-label="Các phân đoạn bản ghi"
          onPointerDown={markManualInteraction}
          onTouchStart={markManualInteraction}
          onWheel={markManualInteraction}
        >
          {transcript.segments.map((segment, segmentIndex) => {
            const isActive = activeSequenceNumber === segment.sequence_number;
            const segmentMatches =
              matchesBySegment.get(segmentIndex) ?? [];
            const containsSelectedMatch = segmentMatches.some(
              (match) => match.matchIndex === selectedMatchIndex,
            );
            const isEditing = editingSegmentId === segment.id;
            const editingAnotherSegment =
              editingSegmentId !== null && !isEditing;
            return (
              <li key={segment.id}>
                {isEditing && onUpdateSegment ? (
                  <TranscriptSegmentEditor
                    segment={segment}
                    isActive={isActive}
                    setContainerRef={(element) => {
                      if (element) {
                        segmentRefs.current.set(
                          segment.sequence_number,
                          element,
                        );
                      } else {
                        segmentRefs.current.delete(segment.sequence_number);
                      }
                    }}
                    onSeek={() => seekTo(segment.start_time)}
                    onSave={onUpdateSegment}
                    onSaved={(updatedSegment) => {
                      setSavedSegmentId(updatedSegment.id);
                      closeEditor(updatedSegment.id);
                    }}
                    onCancel={() => closeEditor(segment.id)}
                  />
                ) : (
                  <div className="transcript-segment-row">
                    <button
                      ref={(element) => {
                        if (element) {
                          segmentRefs.current.set(
                            segment.sequence_number,
                            element,
                          );
                        } else {
                          segmentRefs.current.delete(
                            segment.sequence_number,
                          );
                        }
                      }}
                      className="transcript-segment"
                      type="button"
                      onClick={(event) =>
                        handleSegmentClick(event, segment.start_time)
                      }
                      aria-current={isActive ? "true" : undefined}
                      aria-label={`Đi đến ${formatTimestamp(
                        segment.start_time,
                      )}: ${segment.text}${
                        containsSelectedMatch
                          ? ". Chứa kết quả tìm kiếm hiện tại."
                          : ""
                      }${segment.is_edited ? ". Đã chỉnh sửa." : ""}`}
                    >
                      <span className="transcript-segment__time">
                        {formatTimestamp(segment.start_time)}
                        {isActive ? (
                          <span className="transcript-segment__active-label">
                            Đang phát
                          </span>
                        ) : null}
                      </span>
                      <span className="transcript-segment__content">
                        <span className="transcript-segment__speaker" title="Backend chưa có speaker diarization">
                          Người nói chưa xác định
                        </span>
                        <span className="transcript-segment__text">
                          {renderSegmentText(segment.text, segmentMatches)}
                        </span>
                        {savedSegmentId === segment.id ? (
                          <span
                            className="transcript-segment__saved"
                            role="status"
                          >
                            Đã lưu
                          </span>
                        ) : segment.is_edited ? (
                          <span className="transcript-segment__edited">
                            Đã chỉnh sửa
                          </span>
                        ) : null}
                      </span>
                    </button>
                    {onUpdateSegment ? (
                      <Button
                        ref={(element) => {
                          if (element) {
                            editButtonRefs.current.set(segment.id, element);
                          } else {
                            editButtonRefs.current.delete(segment.id);
                          }
                        }}
                        className="transcript-segment__edit"
                        variant="ghost"
                        disabled={editingAnotherSegment}
                        aria-label={`Chỉnh sửa phân đoạn tại ${formatTimestamp(
                          segment.start_time,
                        )}`}
                        onClick={() => {
                          markManualInteraction();
                          setSavedSegmentId(null);
                          setEditingSegmentId(segment.id);
                        }}
                      >
                        Chỉnh sửa
                      </Button>
                    ) : null}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      ) : null}
    </>
  );
}
