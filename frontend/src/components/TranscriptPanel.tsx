import { TranscriptPlayback } from "../features/transcript/TranscriptPlayback";
import type { TranscriptResponse } from "../types/api";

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

      <TranscriptPlayback
        audioUrl={audioUrl}
        fileName={fileName}
        transcript={transcript}
      />
    </section>
  );
}
