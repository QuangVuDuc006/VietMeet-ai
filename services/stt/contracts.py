"""Dependency-light internal contracts for staged speech-to-text processing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

CANONICAL_WAV_FRAME_SECONDS = 1 / 16_000
_FRAME_COMPARISON_EPSILON_SECONDS = 1e-12


def _require_finite(value: float, field_name: str) -> None:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be finite")
    try:
        finite = math.isfinite(value)
    except TypeError as exc:
        raise ValueError(f"{field_name} must be finite") from exc
    if not finite:
        raise ValueError(f"{field_name} must be finite")


class TranscriptionOutcome(StrEnum):
    """Outcome that distinguishes a transcript from intentional silence."""

    TRANSCRIBED = "transcribed"
    NO_SPEECH = "no_speech"


@dataclass(frozen=True, slots=True)
class VadPolicy:
    """Voice-activity policy; disabled preserves the legacy model call."""

    enabled: bool = False
    threshold: float = 0.5
    min_speech_duration_ms: int = 0
    min_silence_duration_ms: int = 2000
    speech_pad_ms: int = 400

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise ValueError("enabled must be a bool")
        _require_finite(self.threshold, "threshold")
        if not 0 <= self.threshold <= 1:
            raise ValueError("threshold must be between 0 and 1")
        for field_name in (
            "min_speech_duration_ms",
            "min_silence_duration_ms",
            "speech_pad_ms",
        ):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field_name} must be a nonnegative integer")


@dataclass(frozen=True, slots=True)
class ChunkPolicy:
    """Audio chunk policy; 300/5 are configurable benchmark candidates."""

    enabled: bool = False
    max_chunk_seconds: float = 300
    overlap_seconds: float = 5

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise ValueError("enabled must be a bool")
        _require_finite(self.max_chunk_seconds, "max_chunk_seconds")
        _require_finite(self.overlap_seconds, "overlap_seconds")
        if self.max_chunk_seconds <= 0:
            raise ValueError("max_chunk_seconds must be positive")
        if self.overlap_seconds < 0:
            raise ValueError("overlap_seconds must be nonnegative")
        if self.overlap_seconds >= self.max_chunk_seconds:
            raise ValueError("overlap_seconds must be less than max_chunk_seconds")
        stride_seconds = self.max_chunk_seconds - self.overlap_seconds
        if stride_seconds < CANONICAL_WAV_FRAME_SECONDS and not math.isclose(
            stride_seconds,
            CANONICAL_WAV_FRAME_SECONDS,
            rel_tol=0.0,
            abs_tol=_FRAME_COMPARISON_EPSILON_SECONDS,
        ):
            raise ValueError("chunk stride must be at least one canonical WAV frame")

    @property
    def stride_seconds(self) -> float:
        """Effective stride, normalized at the canonical-frame float boundary."""

        stride_seconds = self.max_chunk_seconds - self.overlap_seconds
        if math.isclose(
            stride_seconds,
            CANONICAL_WAV_FRAME_SECONDS,
            rel_tol=0.0,
            abs_tol=_FRAME_COMPARISON_EPSILON_SECONDS,
        ):
            return CANONICAL_WAV_FRAME_SECONDS
        return stride_seconds


@dataclass(frozen=True, slots=True)
class OwnershipInterval:
    """Original-audio interval owned by one decode window."""

    start_seconds: float
    end_seconds: float
    includes_end: bool = False

    def __post_init__(self) -> None:
        _require_finite(self.start_seconds, "start_seconds")
        _require_finite(self.end_seconds, "end_seconds")
        if self.start_seconds < 0 or self.end_seconds < self.start_seconds:
            raise ValueError("ownership interval must be ordered and nonnegative")

    def contains(self, timestamp_seconds: float) -> bool:
        if self.includes_end and timestamp_seconds == self.end_seconds:
            return self.start_seconds <= timestamp_seconds
        return self.start_seconds <= timestamp_seconds < self.end_seconds


@dataclass(frozen=True, slots=True)
class CanonicalWavWindow:
    """Bounded decode window whose offsets remain relative to the original WAV."""

    sequence_number: int
    start_seconds: float
    end_seconds: float
    ownership: OwnershipInterval

    def __post_init__(self) -> None:
        _require_finite(self.start_seconds, "start_seconds")
        _require_finite(self.end_seconds, "end_seconds")
        if self.sequence_number < 0:
            raise ValueError("sequence_number must be nonnegative")
        if self.start_seconds < 0 or self.end_seconds <= self.start_seconds:
            raise ValueError("window must have positive duration and nonnegative bounds")
        if (
            self.ownership.start_seconds < self.start_seconds
            or self.ownership.end_seconds > self.end_seconds
        ):
            raise ValueError("ownership must be contained by its decode window")

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds


@dataclass(frozen=True, slots=True)
class CanonicalWavChunkPlan:
    """Frame-authoritative slice plan with a derived seconds-based window."""

    start_frame: int
    end_frame: int
    window: CanonicalWavWindow

    def __post_init__(self) -> None:
        if (
            isinstance(self.start_frame, bool)
            or not isinstance(self.start_frame, int)
            or self.start_frame < 0
        ):
            raise ValueError("start_frame must be a nonnegative integer")
        if (
            isinstance(self.end_frame, bool)
            or not isinstance(self.end_frame, int)
            or self.end_frame <= self.start_frame
        ):
            raise ValueError("end_frame must be an integer after start_frame")


@dataclass(frozen=True, slots=True)
class TranscriptionDiagnostics:
    """Immutable evidence captured during the most recent production transcription."""

    primary_vad_intervals: tuple[tuple[float, float], ...] | None
    primary_vad_provenance: str
    chunk_windows: tuple[CanonicalWavWindow, ...]
    model_call_seconds: tuple[float, ...]
    seam_reconciliation: object | None


@dataclass(frozen=True, slots=True)
class ChunkTranscriptSegment:
    """Decoder segment with timestamps relative to its chunk window."""

    sequence_number: int
    start_time: float
    end_time: float
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class AbsoluteRawTranscriptSegment:
    """Absolute segment retaining source provenance during deterministic merge."""

    chunk_sequence_number: int
    source_sequence_number: int
    start_time: float
    end_time: float
    text: str
    confidence: float | None
    decode_edge_distance: float


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """Final absolute, ordered transcript segment."""

    sequence_number: int
    start_time: float
    end_time: float
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class ChunkObservation:
    """VAD observation for a planned chunk."""

    window: CanonicalWavWindow
    has_speech: bool


@dataclass(frozen=True, slots=True)
class ChunkTranscriptionResult:
    """Raw decoder result for one planned chunk."""

    window: CanonicalWavWindow
    segments: tuple[ChunkTranscriptSegment, ...]
    language: str | None = None
    language_probability: float | None = None
    inference_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class FinalTranscriptionResult:
    """Merged STT result, including a first-class no-speech outcome."""

    outcome: TranscriptionOutcome
    language: str | None
    language_probability: float | None
    duration_seconds: float
    segments: tuple[TranscriptSegment, ...]
    inference_seconds: float

    def __post_init__(self) -> None:
        if not isinstance(self.outcome, TranscriptionOutcome):
            raise ValueError("outcome must be a TranscriptionOutcome")
        _require_finite(self.duration_seconds, "duration_seconds")
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        _require_finite(self.inference_seconds, "inference_seconds")
        if self.inference_seconds < 0:
            raise ValueError("inference_seconds must be nonnegative")
        if self.language_probability is not None:
            _require_finite(self.language_probability, "language_probability")
            if not 0 <= self.language_probability <= 1:
                raise ValueError("language_probability must be between 0 and 1")
        if self.outcome is TranscriptionOutcome.NO_SPEECH and self.segments:
            raise ValueError("NO_SPEECH requires empty segments")
        if self.outcome is TranscriptionOutcome.TRANSCRIBED and not self.segments:
            raise ValueError("TRANSCRIBED requires at least one segment")
