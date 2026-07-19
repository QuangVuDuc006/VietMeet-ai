import logging
import math
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, NoReturn, Protocol

logger = logging.getLogger(__name__)

MAX_SEGMENT_TEXT_LENGTH = 10_000
# Whisper timestamps have 20 ms resolution and the final padded decoding window can
# extend slightly beyond the duration reported by ffprobe. Only this small bounded
# overrun is eligible for clamping; larger overruns remain invalid model output.
DURATION_TOLERANCE_SECONDS = 0.5
# Adjacent decoded segments can overlap by a few timestamp quanta. Preserve their
# model order while rejecting overlaps large enough to make the timeline ambiguous.
TIMESTAMP_OVERLAP_TOLERANCE_SECONDS = 0.1
WHITESPACE = re.compile(r"\s+")


class SpeechToTextError(Exception):
    """Base class for transcription failures safe to log and persist by category."""

    category = "speech_to_text_error"
    safe_message = "Speech-to-text processing failed."

    def __str__(self) -> str:
        return self.safe_message


class ModelUnavailableError(SpeechToTextError):
    category = "model_unavailable"
    safe_message = "The speech-to-text model is unavailable."


class ModelInitializationError(ModelUnavailableError):
    category = "model_initialization_failed"


class UnsupportedDeviceConfigurationError(ModelUnavailableError):
    category = "unsupported_device_configuration"
    safe_message = "Speech-to-text device configuration is unsupported."


class TranscriptionInferenceError(SpeechToTextError):
    category = "transcription_inference_failed"


class TranscriptionTimeoutError(TranscriptionInferenceError):
    category = "transcription_timeout"
    safe_message = "Speech-to-text processing timed out."


class ProcessedAudioMissingError(SpeechToTextError):
    category = "processed_audio_missing"
    safe_message = "The processed audio is unavailable."


class InvalidProcessedAudioPathError(SpeechToTextError):
    category = "invalid_processed_audio_path"
    safe_message = "The processed audio reference is invalid."


class InvalidTranscriptionResultError(SpeechToTextError):
    category = "invalid_transcription_result"
    safe_message = "The speech-to-text model returned an invalid result."

    def __init__(self, validation_rule: str = "invalid_transcription_result") -> None:
        super().__init__()
        self.validation_rule = validation_rule


class EmptyTranscriptionError(InvalidTranscriptionResultError):
    category = "empty_transcription"
    safe_message = "The speech-to-text model returned no transcript."


class TranscriptPersistenceError(SpeechToTextError):
    category = "transcript_persistence_failed"
    safe_message = "The transcript could not be saved."


class ModelDownloadError(ModelUnavailableError):
    category = "model_download_failed"


@dataclass(frozen=True, slots=True)
class TranscriptSegmentResult:
    sequence_number: int
    start_time: float
    end_time: float
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    language: str
    language_probability: float | None
    duration_seconds: float | None
    segments: list[TranscriptSegmentResult]
    inference_seconds: float


@dataclass(frozen=True, slots=True)
class RawTranscriptSegmentResult:
    """One model segment before production output validation or timestamp repair."""

    sequence_number: object
    start: object
    end: object
    text: object


@dataclass(frozen=True, slots=True)
class RawTranscriptionResult:
    """Model output retained exactly enough for offline evaluation diagnostics."""

    language: object
    language_probability: object
    duration_seconds: float
    segments: list[RawTranscriptSegmentResult]
    inference_seconds: float


@dataclass(frozen=True, slots=True)
class RuntimeConfiguration:
    device: str
    compute_type: str


class WhisperModel(Protocol):
    def transcribe(self, audio: str, **kwargs: object) -> tuple[Iterable[Any], Any]: ...


ModelFactory = Callable[..., WhisperModel]
CudaDetector = Callable[[], bool]


def _default_cuda_detector() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        logger.warning("CUDA detection failed; selecting the CPU speech-to-text runtime")
        return False


def _default_model_factory(model_size: str, **kwargs: object) -> WhisperModel:
    from faster_whisper import WhisperModel as FasterWhisperModel

    return FasterWhisperModel(model_size, **kwargs)


def select_runtime(
    configured_device: str,
    configured_compute_type: str,
    cuda_detector: CudaDetector = _default_cuda_detector,
) -> RuntimeConfiguration:
    if configured_device not in {"auto", "cpu", "cuda"}:
        raise UnsupportedDeviceConfigurationError
    if configured_compute_type not in {"auto", "float16", "int8", "int8_float16", "float32"}:
        raise UnsupportedDeviceConfigurationError

    if configured_device == "auto":
        device = "cuda" if cuda_detector() else "cpu"
    else:
        device = configured_device
    compute_type = configured_compute_type
    if compute_type == "auto":
        compute_type = "float16" if device == "cuda" else "int8"
    return RuntimeConfiguration(device=device, compute_type=compute_type)


def resolve_processed_audio_path(storage_key: str, processed_root: Path) -> Path:
    """Resolve a server-created storage key without allowing absolute or escaping paths."""

    if not storage_key or "\x00" in storage_key:
        raise InvalidProcessedAudioPathError
    normalized_key = storage_key.replace("\\", "/")
    pure_key = PurePosixPath(normalized_key)
    windows_key = PureWindowsPath(storage_key)
    if (
        pure_key.is_absolute()
        or windows_key.is_absolute()
        or windows_key.drive
        or ".." in pure_key.parts
    ):
        raise InvalidProcessedAudioPathError
    if pure_key.name.endswith(".processing.wav") or pure_key.suffix.lower() != ".wav":
        raise InvalidProcessedAudioPathError

    try:
        root = processed_root.expanduser().resolve()
        candidate = (root / Path(*pure_key.parts)).resolve()
        if not candidate.is_relative_to(root):
            raise InvalidProcessedAudioPathError
        if not candidate.is_file() or candidate.stat().st_size <= 0:
            raise ProcessedAudioMissingError
    except SpeechToTextError:
        raise
    except OSError as exc:
        raise ProcessedAudioMissingError from exc
    return candidate


class SpeechToTextService:
    """Lazy, reusable faster-whisper adapter with strict output validation."""

    def __init__(
        self,
        *,
        model_size: str,
        device: str,
        compute_type: str,
        language: str,
        beam_size: int,
        model_cache_directory: Path | None = None,
        model_factory: ModelFactory = _default_model_factory,
        cuda_detector: CudaDetector = _default_cuda_detector,
    ) -> None:
        self.model_size = model_size
        self.language = language
        self.beam_size = beam_size
        self.model_cache_directory = model_cache_directory
        self._configured_device = device
        self._configured_compute_type = compute_type
        self._model_factory = model_factory
        self._cuda_detector = cuda_detector
        self._model: WhisperModel | None = None
        self._runtime: RuntimeConfiguration | None = None
        self._model_lock = threading.Lock()

    @property
    def runtime(self) -> RuntimeConfiguration | None:
        return self._runtime

    def _get_model(self) -> WhisperModel:
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            runtime = select_runtime(
                self._configured_device,
                self._configured_compute_type,
                self._cuda_detector,
            )
            kwargs: dict[str, object] = {
                "device": runtime.device,
                "compute_type": runtime.compute_type,
            }
            if self.model_cache_directory is not None:
                kwargs["download_root"] = str(self.model_cache_directory)
            logger.info(
                "Initializing speech-to-text model model=%s device=%s compute_type=%s",
                self.model_size,
                runtime.device,
                runtime.compute_type,
            )
            try:
                model = self._model_factory(self.model_size, **kwargs)
            except Exception as exc:
                raise ModelInitializationError from exc
            self._runtime = runtime
            self._model = model
            return model

    def transcribe_for_evaluation(
        self,
        audio_path: Path,
        duration_seconds: float,
    ) -> RawTranscriptionResult:
        """Run the production model call without validating or clamping model segments."""

        if not math.isfinite(duration_seconds):
            self._reject_result(
                rule="audio_duration_not_finite",
                audio_duration=duration_seconds,
            )
        if duration_seconds <= 0:
            self._reject_result(
                rule="audio_duration_not_positive",
                audio_duration=duration_seconds,
            )
        try:
            if not audio_path.is_file() or audio_path.stat().st_size <= 0:
                raise ProcessedAudioMissingError
        except OSError as exc:
            raise ProcessedAudioMissingError from exc

        model = self._get_model()
        started_at = time.monotonic()
        try:
            model_segments, info = model.transcribe(
                str(audio_path),
                language=self.language,
                beam_size=self.beam_size,
                vad_filter=False,
                word_timestamps=False,
            )
            segments = [
                RawTranscriptSegmentResult(
                    sequence_number=getattr(segment, "id", segment_index),
                    start=getattr(segment, "start", None),
                    end=getattr(segment, "end", None),
                    text=getattr(segment, "text", None),
                )
                for segment_index, segment in enumerate(model_segments)
            ]
        except SpeechToTextError:
            raise
        except Exception as exc:
            raise TranscriptionInferenceError from exc
        inference_seconds = time.monotonic() - started_at

        return RawTranscriptionResult(
            language=getattr(info, "language", self.language),
            language_probability=getattr(info, "language_probability", None),
            duration_seconds=duration_seconds,
            segments=segments,
            inference_seconds=inference_seconds,
        )

    def transcribe(self, audio_path: Path, duration_seconds: float) -> TranscriptionResult:
        raw_result = self.transcribe_for_evaluation(audio_path, duration_seconds)
        segments = self._validate_segments(raw_result.segments, duration_seconds)

        raw_language = raw_result.language or self.language
        if not isinstance(raw_language, str):
            self._reject_result(
                rule="language_unsupported_type",
                audio_duration=duration_seconds,
            )
        language = raw_language.strip()
        if not language:
            self._reject_result(
                rule="language_empty",
                audio_duration=duration_seconds,
            )
        if len(language) > 10:
            self._reject_result(
                rule="language_too_long",
                audio_duration=duration_seconds,
            )
        probability = self._optional_probability(
            raw_result.language_probability,
            duration_seconds,
        )
        return TranscriptionResult(
            language=language,
            language_probability=probability,
            duration_seconds=duration_seconds,
            segments=segments,
            inference_seconds=raw_result.inference_seconds,
        )

    def _optional_probability(
        self,
        value: object,
        duration_seconds: float,
    ) -> float | None:
        if value is None:
            return None
        try:
            probability = self._float_like(value)
        except (TypeError, ValueError, OverflowError) as exc:
            self._log_invalid_result(
                rule="language_probability_unsupported_type",
                audio_duration=duration_seconds,
            )
            raise InvalidTranscriptionResultError("language_probability_unsupported_type") from exc
        if not math.isfinite(probability):
            self._reject_result(
                rule="language_probability_not_finite",
                audio_duration=duration_seconds,
            )
        if not 0 <= probability <= 1:
            self._reject_result(
                rule="language_probability_out_of_range",
                audio_duration=duration_seconds,
            )
        return probability

    @staticmethod
    def _float_like(value: object) -> float:
        """Convert real scalar-like model values without accepting textual timestamps."""

        if isinstance(value, (bool, str, bytes, bytearray)):
            raise TypeError
        return float(value)  # type: ignore[arg-type]

    def _validate_segments(
        self,
        model_segments: Iterable[Any],
        duration_seconds: float,
    ) -> list[TranscriptSegmentResult]:
        validated: list[TranscriptSegmentResult] = []
        previous_start: float | None = None
        previous_end: float | None = None
        last_segment_metadata: dict[str, int | float | None] = {
            "segment_index": None,
            "start": None,
            "end": None,
            "raw_text_length": None,
            "normalized_text_length": None,
        }
        for segment_index, segment in enumerate(model_segments):
            raw_text = getattr(segment, "text", None)
            raw_text_length = len(raw_text) if isinstance(raw_text, str) else None
            if not isinstance(raw_text, str) or "\x00" in raw_text:
                rule = (
                    "text_unsupported_type" if not isinstance(raw_text, str) else "text_null_byte"
                )
                self._reject_result(
                    rule=rule,
                    segment_index=segment_index,
                    previous_start=previous_start,
                    previous_end=previous_end,
                    audio_duration=duration_seconds,
                    raw_text_length=raw_text_length,
                )
            text = WHITESPACE.sub(" ", raw_text).strip()
            normalized_text_length = len(text)
            last_segment_metadata = {
                "segment_index": segment_index,
                "start": None,
                "end": None,
                "raw_text_length": raw_text_length,
                "normalized_text_length": normalized_text_length,
            }
            if not text:
                continue
            if len(text) > MAX_SEGMENT_TEXT_LENGTH:
                self._reject_result(
                    rule="text_too_long",
                    segment_index=segment_index,
                    previous_start=previous_start,
                    previous_end=previous_end,
                    audio_duration=duration_seconds,
                    raw_text_length=raw_text_length,
                    normalized_text_length=normalized_text_length,
                )
            try:
                start = self._float_like(segment.start)
            except (AttributeError, TypeError, ValueError, OverflowError) as exc:
                self._log_invalid_result(
                    rule="start_unsupported_type",
                    segment_index=segment_index,
                    previous_start=previous_start,
                    previous_end=previous_end,
                    audio_duration=duration_seconds,
                    raw_text_length=raw_text_length,
                    normalized_text_length=normalized_text_length,
                )
                raise InvalidTranscriptionResultError("start_unsupported_type") from exc
            try:
                end = self._float_like(segment.end)
            except (AttributeError, TypeError, ValueError, OverflowError) as exc:
                self._log_invalid_result(
                    rule="end_unsupported_type",
                    segment_index=segment_index,
                    start=start,
                    previous_start=previous_start,
                    previous_end=previous_end,
                    audio_duration=duration_seconds,
                    raw_text_length=raw_text_length,
                    normalized_text_length=normalized_text_length,
                )
                raise InvalidTranscriptionResultError("end_unsupported_type") from exc

            last_segment_metadata["start"] = start
            last_segment_metadata["end"] = end
            diagnostic = {
                "segment_index": segment_index,
                "start": start,
                "end": end,
                "previous_start": previous_start,
                "previous_end": previous_end,
                "audio_duration": duration_seconds,
                "raw_text_length": raw_text_length,
                "normalized_text_length": normalized_text_length,
            }
            if not math.isfinite(start):
                self._reject_result(rule="start_not_finite", **diagnostic)
            if not math.isfinite(end):
                self._reject_result(rule="end_not_finite", **diagnostic)
            if start < 0:
                self._reject_result(rule="start_negative", **diagnostic)
            if end <= start:
                self._reject_result(rule="end_not_after_start", **diagnostic)
            if end > duration_seconds:
                if end > duration_seconds + DURATION_TOLERANCE_SECONDS:
                    self._reject_result(
                        rule="end_beyond_duration_tolerance",
                        **diagnostic,
                    )
                if duration_seconds <= start:
                    self._reject_result(
                        rule="duration_clamp_not_after_start",
                        **diagnostic,
                    )
                end = duration_seconds
            if previous_start is not None and start < previous_start:
                self._reject_result(rule="start_before_previous_start", **diagnostic)
            if previous_end is not None and end < previous_end:
                self._reject_result(rule="end_before_previous_end", **diagnostic)
            if (
                previous_end is not None
                and start + TIMESTAMP_OVERLAP_TOLERANCE_SECONDS < previous_end
            ):
                self._reject_result(
                    rule="segment_overlap_exceeds_tolerance",
                    **diagnostic,
                )
            validated.append(
                TranscriptSegmentResult(
                    sequence_number=len(validated),
                    start_time=start,
                    end_time=end,
                    text=text,
                    confidence=None,
                )
            )
            previous_start = start
            previous_end = end
        if not validated:
            self._log_invalid_result(
                rule="all_segments_empty",
                previous_start=previous_start,
                previous_end=previous_end,
                audio_duration=duration_seconds,
                **last_segment_metadata,
            )
            raise EmptyTranscriptionError("all_segments_empty")
        return validated

    def _reject_result(
        self,
        *,
        rule: str,
        segment_index: int | None = None,
        start: float | None = None,
        end: float | None = None,
        previous_start: float | None = None,
        previous_end: float | None = None,
        audio_duration: float | None = None,
        raw_text_length: int | None = None,
        normalized_text_length: int | None = None,
    ) -> NoReturn:
        self._log_invalid_result(
            rule=rule,
            segment_index=segment_index,
            start=start,
            end=end,
            previous_start=previous_start,
            previous_end=previous_end,
            audio_duration=audio_duration,
            raw_text_length=raw_text_length,
            normalized_text_length=normalized_text_length,
        )
        raise InvalidTranscriptionResultError(rule)

    def _log_invalid_result(
        self,
        *,
        rule: str,
        segment_index: int | None = None,
        start: float | None = None,
        end: float | None = None,
        previous_start: float | None = None,
        previous_end: float | None = None,
        audio_duration: float | None = None,
        raw_text_length: int | None = None,
        normalized_text_length: int | None = None,
    ) -> None:
        runtime = self.runtime
        logger.warning(
            (
                "Invalid transcription result segment_index=%s start=%s end=%s "
                "previous_start=%s previous_end=%s audio_duration_seconds=%s "
                "duration_tolerance_seconds=%s raw_text_length=%s "
                "normalized_text_length=%s validation_rule=%s model=%s device=%s "
                "compute_type=%s"
            ),
            segment_index,
            start,
            end,
            previous_start,
            previous_end,
            audio_duration,
            DURATION_TOLERANCE_SECONDS,
            raw_text_length,
            normalized_text_length,
            rule,
            self.model_size,
            runtime.device if runtime else self._configured_device,
            runtime.compute_type if runtime else self._configured_compute_type,
        )
