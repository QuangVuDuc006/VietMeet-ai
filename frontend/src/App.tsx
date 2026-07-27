import { useEffect, useMemo, useState } from "react";

import { JobProgress } from "./components/JobProgress";
import {
  FailedState,
  InitialState,
  TranscriptLoadingState,
} from "./components/ResultStates";
import { TranscriptPanel } from "./components/TranscriptPanel";
import { ThemeToggle } from "./components/ThemeToggle";
import { UploadPanel } from "./components/UploadPanel";
import { useTranscriptionJob } from "./hooks/useTranscriptionJob";

export function App() {
  const { state, start, retry, cancelUpload, reset } = useTranscriptionJob();
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!audioFile) {
      setAudioUrl(null);
      return;
    }
    const objectUrl = URL.createObjectURL(audioFile);
    setAudioUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [audioFile]);

  const isBusy = useMemo(
    () =>
      state.phase === "uploading" ||
      state.phase === "processing" ||
      state.phase === "loading-transcript",
    [state.phase],
  );

  const begin = (file: File, title?: string) => {
    setAudioFile(file);
    void start(title ? { file, title } : { file });
  };

  const beginNew = () => {
    reset();
    setAudioFile(null);
  };

  return (
    <div className="app-shell">
      <header className="site-header">
        <a className="wordmark" href="/" aria-label="VietMeet, trang chính">
          <span className="wordmark__name">VIETMEET</span>
          <span className="wordmark__descriptor">Vietnamese STT</span>
        </a>
        <div className="header-actions">
          <span className="environment-label">MVP cục bộ</span>
          <ThemeToggle />
        </div>
      </header>

      <main>
        <section className="intro" aria-labelledby="page-title">
          <div>
            <p className="eyebrow">Nhận dạng giọng nói tiếng Việt</p>
            <h1 id="page-title">
              Từ cuộc trò chuyện đến bản ghi có thể kiểm chứng.
            </h1>
          </div>
          <p className="intro__summary">
            Tải âm thanh thực, theo dõi tiến độ từ worker và kiểm tra từng câu
            ngay trên bản ghi.
          </p>
        </section>

        <div className="workspace">
          <UploadPanel
            isBusy={isBusy}
            isUploading={state.phase === "uploading"}
            onCancelUpload={cancelUpload}
            onStart={begin}
          />

          <div className="result-column" aria-live="polite">
            {state.phase === "idle" ? <InitialState /> : null}

            {state.phase === "uploading" ||
            state.phase === "processing" ? (
              <JobProgress
                job={state.job}
                uploadProgress={state.uploadProgress}
                isUploading={state.phase === "uploading"}
                connectionMessage={state.connectionMessage}
              />
            ) : null}

            {state.phase === "loading-transcript" ? (
              <TranscriptLoadingState />
            ) : null}

            {(state.phase === "completed" ||
              state.phase === "no-speech") &&
            state.transcript ? (
              <>
                <TranscriptPanel
                  audioUrl={audioUrl}
                  fileName={audioFile?.name ?? null}
                  transcript={state.transcript}
                />
                <button
                  type="button"
                  className="button button--secondary new-job-button"
                  onClick={beginNew}
                >
                  Chuyển âm thanh khác
                </button>
              </>
            ) : null}

            {state.phase === "failed" && state.errorMessage ? (
              <FailedState
                message={state.errorMessage}
                onRetry={retry}
                onReset={beginNew}
              />
            ) : null}
          </div>
        </div>
      </main>

      <footer>
        <span>VietMeet AI</span>
        <span>Dữ liệu và suy luận nằm trong môi trường demo cục bộ.</span>
      </footer>
    </div>
  );
}
