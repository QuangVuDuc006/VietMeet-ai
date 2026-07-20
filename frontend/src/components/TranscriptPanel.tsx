import { useRef, useState } from "react";

import type { TranscriptResponse } from "../types/api";
import { formatTimestamp } from "../utils/formatTime";

interface TranscriptPanelProps {
  audioUrl: string | null;
  fileName: string | null;
  transcript: TranscriptResponse;
}

export function TranscriptPanel({
  audioUrl,
  fileName,
  transcript,
}: TranscriptPanelProps) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [activeSequenceNumber, setActiveSequenceNumber] = useState<
    number | null
  >(null);

  const updateActiveSegment = (seconds: number) => {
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

  const seekTo = (seconds: number) => {
    if (!audioRef.current) {
      return;
    }
    audioRef.current.currentTime = seconds;
    updateActiveSegment(seconds);
  };

  return (
    <section className="transcript-panel" aria-labelledby="transcript-title">
      <div className="transcript-panel__header">
        <div>
          <p className="eyebrow">Bản ghi hoàn tất</p>
          <h2 id="transcript-title">Nội dung cuộc họp</h2>
        </div>
        <dl className="transcript-meta">
          <div>
            <dt>Ngôn ngữ</dt>
            <dd>{transcript.language}</dd>
          </div>
          <div>
            <dt>Mô hình</dt>
            <dd>{transcript.model}</dd>
          </div>
        </dl>
      </div>

      {audioUrl ? (
        <div className="audio-player">
          <span>{fileName ?? "Âm thanh cục bộ"}</span>
          <audio
            ref={audioRef}
            src={audioUrl}
            controls
            preload="metadata"
            onTimeUpdate={(event) =>
              updateActiveSegment(event.currentTarget.currentTime)
            }
          >
            Trình duyệt của bạn không hỗ trợ phát âm thanh.
          </audio>
        </div>
      ) : null}

      {transcript.segments.length === 0 ? (
        <div className="no-speech-state" role="status">
          <h3>Không phát hiện lời nói</h3>
          <p>
            Công việc đã hoàn tất nhưng không có phân đoạn lời nói để hiển thị.
            Bạn vẫn có thể nghe lại tệp gốc bằng trình phát ở trên.
          </p>
        </div>
      ) : (
        <ol className="transcript-list" aria-label="Các phân đoạn bản ghi">
          {transcript.segments.map((segment) => {
            const isActive = activeSequenceNumber === segment.sequence_number;
            return (
              <li key={segment.sequence_number}>
                <button
                  className="transcript-segment"
                  type="button"
                  onClick={() => seekTo(segment.start_time)}
                  aria-current={isActive ? "true" : undefined}
                  aria-label={`Đi đến ${formatTimestamp(segment.start_time)}: ${
                    segment.text
                  }`}
                >
                  <span className="transcript-segment__time">
                    {formatTimestamp(segment.start_time)}
                  </span>
                  <span className="transcript-segment__text">
                    {segment.text}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
