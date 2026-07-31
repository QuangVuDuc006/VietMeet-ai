import {
  useEffect,
  useState,
  type CSSProperties,
  type RefObject,
} from "react";

import { IconButton } from "../../components/ui";
import { formatTimestamp } from "../../utils/formatTime";

const SPEEDS = [1, 1.25, 1.5, 2] as const;
const WAVEFORM = [8, 15, 21, 12, 26, 18, 10, 23, 30, 17, 12, 25, 19, 8, 16, 28, 14, 22, 11, 18, 27, 13, 20, 9];

export interface MeetingAudioPlayerProps {
  audioRef: RefObject<HTMLAudioElement | null>;
  audioUrl: string;
  fileName: string;
  fallbackDuration?: number | null;
  onTimeUpdate: (seconds: number) => void;
  onAudioError?: () => void;
  onAudioReady?: () => void;
}

function PlayIcon({ isPlaying }: { isPlaying: boolean }) {
  return isPlaying
    ? <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7Zm6 0h4v14h-4Z" /></svg>
    : <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 5 11 7-11 7Z" /></svg>;
}

export function MeetingAudioPlayer({
  audioRef,
  audioUrl,
  fileName,
  fallbackDuration = null,
  onTimeUpdate,
  onAudioError,
  onAudioReady,
}: MeetingAudioPlayerProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(fallbackDuration ?? 0);
  const [volume, setVolume] = useState(1);
  const [speed, setSpeed] = useState<number>(1);
  const [isMenuOpen, setIsMenuOpen] = useState(false);

  useEffect(() => {
    setIsPlaying(false);
    setCurrentTime(0);
    setDuration(fallbackDuration ?? 0);
    setIsMenuOpen(false);
  }, [audioUrl, fallbackDuration]);

  const togglePlayback = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) {
      const playResult = audio.play();
      playResult?.catch(() => setIsPlaying(false));
    } else {
      audio.pause();
    }
  };

  const seek = (value: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = value;
    setCurrentTime(value);
    onTimeUpdate(value);
  };

  const cycleSpeed = () => {
    const currentIndex = SPEEDS.indexOf(speed as (typeof SPEEDS)[number]);
    const next = SPEEDS[(currentIndex + 1) % SPEEDS.length];
    setSpeed(next);
    if (audioRef.current) audioRef.current.playbackRate = next;
  };

  return (
    <div className="meeting-audio-player" id="meeting-audio">
      <audio
        ref={audioRef}
        src={audioUrl}
        preload="metadata"
        aria-label={`Phát âm thanh ${fileName}`}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onEnded={() => setIsPlaying(false)}
        onCanPlay={onAudioReady}
        onError={onAudioError}
        onLoadedMetadata={(event) => {
          const nextDuration = event.currentTarget.duration;
          if (Number.isFinite(nextDuration) && nextDuration > 0) setDuration(nextDuration);
        }}
        onTimeUpdate={(event) => {
          const nextTime = event.currentTarget.currentTime;
          setCurrentTime(nextTime);
          onTimeUpdate(nextTime);
        }}
      >Trình duyệt của bạn không hỗ trợ phát âm thanh.</audio>

      <div className="meeting-audio-player__identity">
        <span className="meeting-audio-player__live" aria-hidden="true" />
        <div><strong>{fileName}</strong><small>Audio cuộc họp</small></div>
      </div>

      <IconButton label={isPlaying ? "Tạm dừng" : "Phát audio"} onClick={togglePlayback}>
        <PlayIcon isPlaying={isPlaying} />
      </IconButton>

      <div className="meeting-audio-player__timeline">
        <div className="meeting-waveform" aria-hidden="true">
          {WAVEFORM.map((height, index) => (
            <i key={index} style={{ "--wave-height": `${height}px` } as CSSProperties} />
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={Math.max(duration, 1)}
          step={0.1}
          value={Math.min(currentTime, Math.max(duration, 1))}
          aria-label="Vị trí phát audio"
          onChange={(event) => seek(Number(event.currentTarget.value))}
        />
      </div>

      <span className="meeting-audio-player__time">{formatTimestamp(currentTime)} / {formatTimestamp(duration)}</span>
      <button className="meeting-audio-player__speed" type="button" aria-label={`Tốc độ phát ${speed} lần`} onClick={cycleSpeed}>{speed}×</button>
      <label className="meeting-audio-player__volume">
        <span className="visually-hidden">Âm lượng</span>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10v4h4l5 4V6l-5 4Zm12-1a4 4 0 0 1 0 6M18 6a8 8 0 0 1 0 12" /></svg>
        <input type="range" min={0} max={1} step={0.05} value={volume} onChange={(event) => {
          const nextVolume = Number(event.currentTarget.value);
          setVolume(nextVolume);
          if (audioRef.current) audioRef.current.volume = nextVolume;
        }} />
      </label>
      <div className="meeting-audio-player__more">
        <IconButton label="Tùy chọn audio" variant="ghost" aria-expanded={isMenuOpen} onClick={() => setIsMenuOpen((value) => !value)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></svg>
        </IconButton>
        {isMenuOpen ? <div className="meeting-audio-player__menu"><a href={audioUrl} target="_blank" rel="noreferrer">Mở audio trong tab mới</a><span>Nguồn audio hỗ trợ tải theo từng khoảng dữ liệu.</span></div> : null}
      </div>
    </div>
  );
}
