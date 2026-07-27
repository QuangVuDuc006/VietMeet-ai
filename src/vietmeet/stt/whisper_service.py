import atexit
import logging
import math
import re
import shutil
import tempfile
import threading
import time
import wave
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, NoReturn, Protocol

from vietmeet.stt.chunking import (
    AmbiguousSegmentOverlapError,
    CanonicalWavReconciliationPlan,
    ChunkMergeError,
    merge_chunk_segments,
    merge_reconciled_chunk_segments,
    plan_wav_chunks,
    plan_wav_seam_reconciliation_bands,
)
from vietmeet.stt.contracts import (
    AbsoluteRawTranscriptSegment,
    CanonicalWavWindow,
    ChunkPolicy,
    ChunkTranscriptionResult,
    ChunkTranscriptSegment,
    OwnershipInterval,
    TranscriptionDiagnostics,
    TranscriptionOutcome,
    VadPolicy,
)

logger = logging.getLogger(__name__)

MAX_SEGMENT_TEXT_LENGTH = 10_000
# Whisper timestamps have 20 ms resolution and the final padded decoding window can
# extend slightly beyond the duration reported by ffprobe. Only this small bounded
# overrun is eligible for clamping; larger overruns remain invalid model output.
DURATION_TOLERANCE_SECONDS = 0.5
# Chunk WAV frame counts are authoritative, but faster-whisper can report a final
# padded segment end beyond an otherwise exact decode window. Keep this bounded to
# the final non-empty segment and clamp it to the authoritative frame boundary.
CHUNK_END_OVERRUN_TOLERANCE_SECONDS = 2.0
# Adjacent decoded segments can overlap by a few timestamp quanta. Preserve their
# model order while rejecting overlaps large enough to make the timeline ambiguous.
TIMESTAMP_OVERLAP_TOLERANCE_SECONDS = 0.1
WHITESPACE = re.compile(r"\s+")
VAD_NO_SPEECH_TOLERANCE_SECONDS = 1e-6
MISSING_MODEL_INFO = object()
CANONICAL_WAV_CHANNELS = 1
CANONICAL_WAV_SAMPLE_WIDTH_BYTES = 2
CANONICAL_WAV_SAMPLE_RATE = 16_000
CANONICAL_WAV_COMPRESSION_TYPE = "NONE"
_PENDING_TEMP_DIRECTORY_LOCK = threading.Lock()
_PENDING_TEMP_DIRECTORIES: set[Path] = set()


def _cleanup_temp_directory(temp_directory: Path) -> bool:
    try:
        shutil.rmtree(temp_directory)
    except FileNotFoundError:
        pass
    except OSError:
        with _PENDING_TEMP_DIRECTORY_LOCK:
            _PENDING_TEMP_DIRECTORIES.add(temp_directory)
        return False
    with _PENDING_TEMP_DIRECTORY_LOCK:
        _PENDING_TEMP_DIRECTORIES.discard(temp_directory)
    return True


def _retry_pending_temp_directory_cleanup() -> None:
    with _PENDING_TEMP_DIRECTORY_LOCK:
        pending_directories = tuple(_PENDING_TEMP_DIRECTORIES)
    for temp_directory in pending_directories:
        _cleanup_temp_directory(temp_directory)


atexit.register(_retry_pending_temp_directory_cleanup)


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


class TemporaryAudioCleanupError(SpeechToTextError):
    category = "temporary_audio_cleanup_failed"
    safe_message = "Temporary speech-to-text audio cleanup failed."


class TemporaryAudioStorageError(SpeechToTextError):
    category = "temporary_audio_storage_failed"
    safe_message = "Temporary speech-to-text audio storage failed."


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
    outcome: TranscriptionOutcome = TranscriptionOutcome.TRANSCRIBED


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


@dataclass(frozen=True, slots=True)
class SeamSpeechIntervalDiagnostics:
    """Frame-truthful evidence for one speech-anchored secondary decode."""

    secondary_window_start: float
    secondary_window_end: float
    secondary_window_start_frame: int
    secondary_window_end_frame: int
    detected_unpadded_intervals_relative: tuple[tuple[float, float], ...]
    detected_unpadded_intervals: tuple[tuple[float, float], ...]
    padded_start_relative: float
    padded_end_relative: float
    padded_start: float
    padded_end: float
    cropped_duration: float
    raw_whisper_timestamps: tuple[tuple[float, float], ...]
    final_absolute_timestamps: tuple[tuple[float, float], ...]
    whisper_inference_seconds: float

    @property
    def unpadded_start(self) -> float:
        return self.detected_unpadded_intervals[0][0]

    @property
    def unpadded_end(self) -> float:
        return self.detected_unpadded_intervals[-1][1]


@dataclass(frozen=True, slots=True)
class SeamReconciliationDiagnostics:
    """Non-persistent details of the one permitted seam recovery pass."""

    implicated_seams: tuple[float, ...]
    secondary_window_boundaries: tuple[tuple[float, float], ...]
    removed_primary_candidates: tuple[AbsoluteRawTranscriptSegment, ...]
    inserted_secondary_candidates: tuple[AbsoluteRawTranscriptSegment, ...]
    speech_intervals: tuple[SeamSpeechIntervalDiagnostics, ...]
    vad_inference_seconds: float
    whisper_inference_seconds: float
    secondary_inference_seconds: float
    final_validation_succeeded: bool
    succeeded: bool
    failure_reason: str | None


@dataclass(frozen=True, slots=True)
class _FrameInterval:
    """End-exclusive interval in canonical PCM frames."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _SpeechCropPlan:
    """Padded decode crop retaining every unpadded Silero observation."""

    start: int
    end: int
    detected_intervals: tuple[_FrameInterval, ...]


@dataclass(slots=True)
class _SeamDecodeAccumulator:
    """Mutable evidence retained even when secondary reconciliation fails."""

    vad_inference_seconds: float = 0.0
    whisper_inference_seconds: float = 0.0
    speech_intervals: list[SeamSpeechIntervalDiagnostics] = field(default_factory=list)

    @property
    def total_inference_seconds(self) -> float:
        return self.vad_inference_seconds + self.whisper_inference_seconds


@dataclass(slots=True)
class _TranscriptionEvidence:
    """Call-local mutable evidence published as an immutable snapshot."""

    chunk_windows: tuple[CanonicalWavWindow, ...] = ()
    model_call_seconds: list[float] = field(default_factory=list)
    seam_reconciliation: SeamReconciliationDiagnostics | None = None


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


def _bundled_silero_speech_timestamps(
    pcm_frames: bytes,
    vad_policy: VadPolicy,
) -> list[dict[str, int]]:
    """Locate unpadded speech using faster-whisper's bundled Silero adapter.

    The import stays local so legacy unchunked calls do not initialize the VAD
    implementation. Canonical signed-16 PCM is converted to the float32 shape
    expected by faster-whisper without resampling or timeline transformation.
    """

    import numpy as np
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    audio = np.frombuffer(pcm_frames, dtype="<i2").astype(np.float32) / 32768.0
    return get_speech_timestamps(
        audio,
        VadOptions(
            threshold=vad_policy.threshold,
            min_speech_duration_ms=vad_policy.min_speech_duration_ms,
            min_silence_duration_ms=vad_policy.min_silence_duration_ms,
            # Padding is applied in canonical frames after retaining the raw
            # intervals so diagnostics and timestamp anchors remain explicit.
            speech_pad_ms=0,
        ),
        sampling_rate=CANONICAL_WAV_SAMPLE_RATE,
    )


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
        vad_policy: VadPolicy | None = None,
        chunk_policy: ChunkPolicy | None = None,
        seam_reconciliation_enabled: bool = True,
        seam_reconciliation_vad_merge_gap_ms: int = 0,
        seam_reconciliation_vad_speech_pad_ms: int | None = None,
    ) -> None:
        self.model_size = model_size
        self.language = language
        self.beam_size = beam_size
        self.model_cache_directory = model_cache_directory
        self._configured_device = device
        self._configured_compute_type = compute_type
        self._model_factory = model_factory
        self._cuda_detector = cuda_detector
        self.vad_policy = vad_policy if vad_policy is not None else VadPolicy()
        self.chunk_policy = chunk_policy if chunk_policy is not None else ChunkPolicy()
        if type(seam_reconciliation_enabled) is not bool:
            raise ValueError("seam_reconciliation_enabled must be a bool")
        for field_name, value in (
            ("seam_reconciliation_vad_merge_gap_ms", seam_reconciliation_vad_merge_gap_ms),
            (
                "seam_reconciliation_vad_speech_pad_ms",
                seam_reconciliation_vad_speech_pad_ms,
            ),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{field_name} must be a nonnegative integer")
        self.seam_reconciliation_enabled = seam_reconciliation_enabled
        self.seam_reconciliation_vad_merge_gap_ms = seam_reconciliation_vad_merge_gap_ms
        self.seam_reconciliation_vad_speech_pad_ms = (
            self.vad_policy.speech_pad_ms
            if seam_reconciliation_vad_speech_pad_ms is None
            else seam_reconciliation_vad_speech_pad_ms
        )
        self._model: WhisperModel | None = None
        self._runtime: RuntimeConfiguration | None = None
        self._model_lock = threading.Lock()
        self._last_seam_reconciliation_diagnostics: SeamReconciliationDiagnostics | None = None
        self._last_transcription_diagnostics: ContextVar[TranscriptionDiagnostics | None] = (
            ContextVar(
                "last_transcription_diagnostics",
                default=None,
            )
        )
        self._transcription_evidence: ContextVar[_TranscriptionEvidence | None] = ContextVar(
            "transcription_evidence",
            default=None,
        )

    @property
    def runtime(self) -> RuntimeConfiguration | None:
        return self._runtime

    @property
    def last_seam_reconciliation_diagnostics(
        self,
    ) -> SeamReconciliationDiagnostics | None:
        return self._last_seam_reconciliation_diagnostics

    @property
    def last_transcription_diagnostics(self) -> TranscriptionDiagnostics | None:
        return self._last_transcription_diagnostics.get()

    def _record_model_call_seconds(self, inference_seconds: float) -> None:
        evidence = self._transcription_evidence.get()
        if evidence is not None:
            evidence.model_call_seconds.append(inference_seconds)

    def _record_seam_reconciliation_diagnostics(
        self,
        diagnostics: SeamReconciliationDiagnostics,
    ) -> None:
        self._last_seam_reconciliation_diagnostics = diagnostics
        evidence = self._transcription_evidence.get()
        if evidence is not None:
            evidence.seam_reconciliation = diagnostics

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
        self._record_model_call_seconds(inference_seconds)

        return RawTranscriptionResult(
            language=getattr(info, "language", self.language),
            language_probability=getattr(info, "language_probability", None),
            duration_seconds=duration_seconds,
            segments=segments,
            inference_seconds=inference_seconds,
        )

    def transcribe(
        self,
        audio_path: Path,
        duration_seconds: float,
        *,
        on_progress: Callable[[int, int], None] | None = None,
        on_merge_start: Callable[[], None] | None = None,
    ) -> TranscriptionResult:
        self._last_transcription_diagnostics.set(None)
        evidence = _TranscriptionEvidence()
        evidence_token = self._transcription_evidence.set(evidence)
        try:
            if self.chunk_policy.enabled:
                return self._transcribe_in_chunks(
                    audio_path,
                    duration_seconds,
                    on_progress=on_progress,
                    on_merge_start=on_merge_start,
                )

            vad_info: object = MISSING_MODEL_INFO
            if self.vad_policy.enabled:
                raw_result, vad_info = self._transcribe_with_vad(
                    audio_path,
                    duration_seconds,
                )
            else:
                raw_result = self.transcribe_for_evaluation(audio_path, duration_seconds)

            try:
                segments = self._validate_segments(raw_result.segments, duration_seconds)
            except EmptyTranscriptionError:
                if not self.vad_policy.enabled:
                    raise
                result = self._validated_no_speech_result(
                    raw_result,
                    vad_info,
                    duration_seconds,
                )
            else:
                language = self._validate_language(raw_result.language, duration_seconds)
                probability = self._optional_probability(
                    raw_result.language_probability,
                    duration_seconds,
                )
                result = TranscriptionResult(
                    language=language,
                    language_probability=probability,
                    duration_seconds=duration_seconds,
                    segments=segments,
                    inference_seconds=raw_result.inference_seconds,
                )
            if on_progress is not None:
                on_progress(1, 1)
            return result
        finally:
            self._last_transcription_diagnostics.set(
                TranscriptionDiagnostics(
                    primary_vad_intervals=None,
                    primary_vad_provenance=("backend_does_not_expose_primary_vad_intervals"),
                    chunk_windows=evidence.chunk_windows,
                    model_call_seconds=tuple(evidence.model_call_seconds),
                    seam_reconciliation=evidence.seam_reconciliation,
                )
            )
            self._transcription_evidence.reset(evidence_token)

    def _transcribe_in_chunks(
        self,
        audio_path: Path,
        duration_seconds: float,
        *,
        on_progress: Callable[[int, int], None] | None,
        on_merge_start: Callable[[], None] | None,
    ) -> TranscriptionResult:
        self._last_seam_reconciliation_diagnostics = None
        _retry_pending_temp_directory_cleanup()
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

        source_stack = ExitStack()
        source_stack.callback(_retry_pending_temp_directory_cleanup)
        try:
            try:
                source_file = source_stack.enter_context(audio_path.open("rb"))
                source_reader = source_stack.enter_context(
                    wave.open(source_file, "rb")  # noqa: SIM115 - owned by this ExitStack
                )
            except (OSError, EOFError, wave.Error) as exc:
                raise InvalidTranscriptionResultError("wav_invalid_or_unsupported") from exc
            frame_count = self._validate_canonical_wav(source_reader, duration_seconds)
            authoritative_duration_seconds = frame_count / CANONICAL_WAV_SAMPLE_RATE
            try:
                chunk_plans = plan_wav_chunks(
                    frame_count,
                    CANONICAL_WAV_SAMPLE_RATE,
                    self.chunk_policy,
                )
                evidence = self._transcription_evidence.get()
                if evidence is not None:
                    evidence.chunk_windows = tuple(plan.window for plan in chunk_plans)
            except ValueError as exc:
                self._log_invalid_result(
                    rule="chunk_plan_invalid",
                    audio_duration=authoritative_duration_seconds,
                )
                raise InvalidTranscriptionResultError("chunk_plan_invalid") from exc
            model = self._get_model()
        except BaseException:
            source_stack.close()
            raise
        chunk_results: list[ChunkTranscriptionResult] = []
        inference_seconds = 0.0
        selected_language: str | None = None
        selected_probability: float | None = None
        any_transcribed = False

        with source_stack:
            for completed, chunk_plan in enumerate(chunk_plans, start=1):
                start_frame = chunk_plan.start_frame
                end_frame = chunk_plan.end_frame
                window = chunk_plan.window
                window_frame_count = end_frame - start_frame
                if window_frame_count <= 0:
                    self._reject_result(
                        rule="wav_chunk_has_no_frames",
                        audio_duration=authoritative_duration_seconds,
                    )
                actual_window_duration = window_frame_count / CANONICAL_WAV_SAMPLE_RATE
                if actual_window_duration > self.chunk_policy.max_chunk_seconds + (
                    1 / CANONICAL_WAV_SAMPLE_RATE
                ):
                    self._reject_result(
                        rule="wav_chunk_exceeds_max_duration",
                        audio_duration=authoritative_duration_seconds,
                    )

                source_reader.setpos(start_frame)
                pcm_frames = source_reader.readframes(window_frame_count)
                expected_bytes = window_frame_count * CANONICAL_WAV_SAMPLE_WIDTH_BYTES
                if len(pcm_frames) != expected_bytes:
                    self._reject_result(
                        rule="wav_truncated",
                        audio_duration=authoritative_duration_seconds,
                    )

                try:
                    temp_directory = Path(tempfile.mkdtemp(prefix="vietmeet-stt-"))
                except OSError as exc:
                    raise TemporaryAudioStorageError from exc
                try:
                    chunk_path = temp_directory / "chunk.wav"
                    try:
                        with wave.open(str(chunk_path), "wb") as chunk_writer:
                            chunk_writer.setnchannels(CANONICAL_WAV_CHANNELS)
                            chunk_writer.setsampwidth(CANONICAL_WAV_SAMPLE_WIDTH_BYTES)
                            chunk_writer.setframerate(CANONICAL_WAV_SAMPLE_RATE)
                            chunk_writer.writeframes(pcm_frames)
                    except OSError as exc:
                        raise TemporaryAudioStorageError from exc

                    raw_result, info = self._transcribe_chunk(
                        model,
                        chunk_path,
                        actual_window_duration,
                    )
                    try:
                        validated_segments = self._validate_segments(
                            raw_result.segments,
                            actual_window_duration,
                            end_overrun_tolerance_seconds=(CHUNK_END_OVERRUN_TOLERANCE_SECONDS),
                            log_chunk_boundary_adjustment=True,
                        )
                    except EmptyTranscriptionError:
                        validated_segments = []
                        if self.vad_policy.enabled:
                            self._validate_empty_vad_chunk(info, actual_window_duration)

                    raw_language = self._model_info_attribute(
                        info,
                        "language",
                        self.language,
                    )
                    raw_probability = self._model_info_attribute(
                        info,
                        "language_probability",
                        None,
                    )
                    language = self._validate_language(raw_language, actual_window_duration)
                    probability = self._optional_probability(
                        raw_probability,
                        actual_window_duration,
                    )
                    if selected_language is None or (
                        probability is not None
                        and (selected_probability is None or probability > selected_probability)
                    ):
                        selected_language = language
                        selected_probability = probability

                    if validated_segments:
                        any_transcribed = True
                    chunk_results.append(
                        ChunkTranscriptionResult(
                            window=window,
                            segments=tuple(
                                ChunkTranscriptSegment(
                                    sequence_number=segment.sequence_number,
                                    start_time=segment.start_time,
                                    end_time=segment.end_time,
                                    text=segment.text,
                                    confidence=segment.confidence,
                                )
                                for segment in validated_segments
                            ),
                            language=language,
                            language_probability=probability,
                            inference_seconds=raw_result.inference_seconds,
                        )
                    )
                    inference_seconds += raw_result.inference_seconds
                finally:
                    # A cleanup failure takes precedence over a simultaneous primary
                    # failure so callers are deterministically told that audio remains.
                    if not _cleanup_temp_directory(temp_directory):
                        raise TemporaryAudioCleanupError

                if on_progress is not None:
                    on_progress(completed, len(chunk_plans))

        if not any_transcribed:
            if not self.vad_policy.enabled:
                raise EmptyTranscriptionError("all_segments_empty")
            return TranscriptionResult(
                language=self._validate_language(self.language, duration_seconds),
                language_probability=selected_probability,
                duration_seconds=authoritative_duration_seconds,
                segments=[],
                inference_seconds=inference_seconds,
                outcome=TranscriptionOutcome.NO_SPEECH,
            )

        if on_merge_start is not None:
            on_merge_start()
        try:
            merged_segments = merge_chunk_segments(
                chunk_results,
                duration_seconds=authoritative_duration_seconds,
            )
        except AmbiguousSegmentOverlapError as exc:
            if (
                not self.seam_reconciliation_enabled
                or not exc.implicated_ownership_seams
                or self.chunk_policy.overlap_seconds <= 0
            ):
                raise InvalidTranscriptionResultError("chunk_merge_ambiguous_overlap") from exc
            merged_segments, reconciliation_inference_seconds = self._reconcile_ambiguous_seams(
                audio_path=audio_path,
                frame_count=frame_count,
                model=model,
                primary_results=chunk_results,
                conflict_error=exc,
            )
            inference_seconds += reconciliation_inference_seconds
        except ChunkMergeError as exc:
            raise InvalidTranscriptionResultError("chunk_merge_invalid") from exc
        if not merged_segments:
            raise EmptyTranscriptionError("all_segments_empty")

        return TranscriptionResult(
            language=selected_language or self.language,
            language_probability=selected_probability,
            duration_seconds=authoritative_duration_seconds,
            segments=[
                TranscriptSegmentResult(
                    sequence_number=segment.sequence_number,
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    text=segment.text,
                    confidence=segment.confidence,
                )
                for segment in merged_segments
            ],
            inference_seconds=inference_seconds,
        )

    def _validate_canonical_wav(
        self,
        reader: wave.Wave_read,
        duration_seconds: float,
    ) -> int:
        if reader.getnchannels() != CANONICAL_WAV_CHANNELS:
            self._reject_result(
                rule="wav_channels_not_mono",
                audio_duration=duration_seconds,
            )
        if reader.getsampwidth() != CANONICAL_WAV_SAMPLE_WIDTH_BYTES:
            self._reject_result(
                rule="wav_sample_width_not_16_bit",
                audio_duration=duration_seconds,
            )
        if reader.getframerate() != CANONICAL_WAV_SAMPLE_RATE:
            self._reject_result(
                rule="wav_sample_rate_not_16000",
                audio_duration=duration_seconds,
            )
        if reader.getcomptype() != CANONICAL_WAV_COMPRESSION_TYPE:
            self._reject_result(
                rule="wav_compression_not_pcm",
                audio_duration=duration_seconds,
            )
        frame_count = reader.getnframes()
        if frame_count <= 0:
            self._reject_result(
                rule="wav_has_no_frames",
                audio_duration=duration_seconds,
            )
        reader.setpos(frame_count - 1)
        if len(reader.readframes(1)) != CANONICAL_WAV_SAMPLE_WIDTH_BYTES:
            self._reject_result(
                rule="wav_truncated",
                audio_duration=duration_seconds,
            )

        wav_duration = frame_count / CANONICAL_WAV_SAMPLE_RATE
        rounding_tolerance = max(math.ulp(wav_duration), math.ulp(duration_seconds))
        if abs(wav_duration - duration_seconds) > (
            (1 / CANONICAL_WAV_SAMPLE_RATE) + rounding_tolerance
        ):
            self._reject_result(
                rule="wav_duration_mismatch",
                audio_duration=duration_seconds,
            )
        return frame_count

    def _transcribe_chunk(
        self,
        model: WhisperModel,
        chunk_path: Path,
        duration_seconds: float,
        *,
        vad_enabled: bool | None = None,
    ) -> tuple[RawTranscriptionResult, object]:
        use_vad = self.vad_policy.enabled if vad_enabled is None else vad_enabled
        kwargs: dict[str, object] = {
            "language": self.language,
            "beam_size": self.beam_size,
            "vad_filter": use_vad,
            "word_timestamps": False,
        }
        if use_vad:
            kwargs["vad_parameters"] = {
                "threshold": self.vad_policy.threshold,
                "min_speech_duration_ms": self.vad_policy.min_speech_duration_ms,
                "min_silence_duration_ms": self.vad_policy.min_silence_duration_ms,
                "speech_pad_ms": self.vad_policy.speech_pad_ms,
            }

        started_at = time.monotonic()
        try:
            model_segments, info = model.transcribe(str(chunk_path), **kwargs)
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
        self._record_model_call_seconds(inference_seconds)
        return (
            RawTranscriptionResult(
                language=MISSING_MODEL_INFO,
                language_probability=MISSING_MODEL_INFO,
                duration_seconds=duration_seconds,
                segments=segments,
                inference_seconds=inference_seconds,
            ),
            info,
        )

    def _plan_secondary_speech_crops(
        self,
        raw_intervals: object,
        *,
        window_frame_count: int,
        audio_duration_seconds: float,
    ) -> tuple[_SpeechCropPlan, ...]:
        """Validate Silero's end-exclusive frames, then pad and coalesce.

        The configurable merge gap defaults to zero: only overlapping or
        immediately adjacent detected intervals are grouped before padding.
        Padded crops that subsequently overlap or touch are also coalesced so
        no source PCM is decoded twice during a reconciliation pass.
        """

        if not isinstance(raw_intervals, (list, tuple)):
            self._reject_result(
                rule="chunk_seam_reconciliation_vad_invalid",
                audio_duration=audio_duration_seconds,
            )
        intervals: list[_FrameInterval] = []
        previous_start = -1
        for raw_interval in raw_intervals:
            if not isinstance(raw_interval, dict):
                self._reject_result(
                    rule="chunk_seam_reconciliation_vad_invalid",
                    audio_duration=audio_duration_seconds,
                )
            start = raw_interval.get("start")
            end = raw_interval.get("end")
            if (
                isinstance(start, bool)
                or not isinstance(start, int)
                or isinstance(end, bool)
                or not isinstance(end, int)
                or start < 0
                or end <= start
                or end > window_frame_count
                or start < previous_start
            ):
                self._reject_result(
                    rule="chunk_seam_reconciliation_vad_invalid",
                    audio_duration=audio_duration_seconds,
                )
            intervals.append(_FrameInterval(start, end))
            previous_start = start

        if not intervals:
            raise InvalidTranscriptionResultError("chunk_seam_reconciliation_no_speech")

        frames_per_millisecond = CANONICAL_WAV_SAMPLE_RATE // 1000
        merge_gap_frames = self.seam_reconciliation_vad_merge_gap_ms * frames_per_millisecond
        speech_pad_frames = self.seam_reconciliation_vad_speech_pad_ms * frames_per_millisecond

        detected_groups: list[list[_FrameInterval]] = []
        for interval in intervals:
            if detected_groups and interval.start <= (
                detected_groups[-1][-1].end + merge_gap_frames
            ):
                detected_groups[-1].append(interval)
            else:
                detected_groups.append([interval])

        padded: list[_SpeechCropPlan] = []
        for group in detected_groups:
            crop = _SpeechCropPlan(
                start=max(0, group[0].start - speech_pad_frames),
                end=min(window_frame_count, max(item.end for item in group) + speech_pad_frames),
                detected_intervals=tuple(group),
            )
            if padded and crop.start <= padded[-1].end:
                previous = padded[-1]
                padded[-1] = _SpeechCropPlan(
                    start=previous.start,
                    end=max(previous.end, crop.end),
                    detected_intervals=previous.detected_intervals + crop.detected_intervals,
                )
            else:
                padded.append(crop)
        return tuple(padded)

    @staticmethod
    def _segment_intersects_detected_speech(
        start_frame: float,
        end_frame: float,
        detected_intervals: tuple[_FrameInterval, ...],
    ) -> bool:
        """Reject hypotheses located wholly in VAD-verified padding/silence."""

        return any(
            min(end_frame, interval.end) > max(start_frame, interval.start)
            for interval in detected_intervals
        )

    def _reconcile_ambiguous_seams(
        self,
        *,
        audio_path: Path,
        frame_count: int,
        model: WhisperModel,
        primary_results: list[ChunkTranscriptionResult],
        conflict_error: AmbiguousSegmentOverlapError,
    ) -> tuple[tuple[Any, ...], float]:
        """Perform one speech-anchored secondary pass against canonical PCM."""

        authoritative_duration_seconds = frame_count / CANONICAL_WAV_SAMPLE_RATE
        try:
            plans = plan_wav_seam_reconciliation_bands(
                conflict_error.implicated_ownership_seams,
                context_seconds=self.chunk_policy.overlap_seconds,
                frame_count=frame_count,
                sample_rate=CANONICAL_WAV_SAMPLE_RATE,
            )
        except ValueError as exc:
            self._record_reconciliation_failure(
                conflict_error,
                (),
                failure_reason="secondary_window_plan_invalid",
            )
            raise InvalidTranscriptionResultError(
                "chunk_seam_reconciliation_window_invalid"
            ) from exc

        secondary_results: list[ChunkTranscriptionResult] = []
        accumulator = _SeamDecodeAccumulator()
        first_secondary_sequence = (
            max(result.window.sequence_number for result in primary_results) + 1
        )
        try:
            with (
                audio_path.open("rb") as source_file,
                wave.open(source_file, "rb") as source_reader,
            ):
                observed_frame_count = self._validate_canonical_wav(
                    source_reader,
                    authoritative_duration_seconds,
                )
                if observed_frame_count != frame_count:
                    self._reject_result(
                        rule="seam_reconciliation_source_changed",
                        audio_duration=authoritative_duration_seconds,
                    )
                for secondary_index, plan in enumerate(plans):
                    secondary_result = self._decode_reconciliation_plan(
                        source_reader=source_reader,
                        plan=plan,
                        sequence_number=first_secondary_sequence + secondary_index,
                        model=model,
                        audio_duration_seconds=authoritative_duration_seconds,
                        accumulator=accumulator,
                    )
                    secondary_results.append(secondary_result)
        except (OSError, EOFError, wave.Error) as exc:
            self._record_reconciliation_failure(
                conflict_error,
                plans,
                accumulator=accumulator,
                failure_reason="secondary_source_read_failed",
            )
            raise InvalidTranscriptionResultError(
                "chunk_seam_reconciliation_source_invalid"
            ) from exc
        except SpeechToTextError as exc:
            failure_reason = "secondary_decode_failed"
            if isinstance(exc, InvalidTranscriptionResultError):
                if exc.validation_rule == "chunk_seam_reconciliation_no_speech":
                    failure_reason = "secondary_vad_no_speech"
                elif exc.validation_rule in {
                    "chunk_seam_reconciliation_vad_failed",
                    "chunk_seam_reconciliation_vad_invalid",
                }:
                    failure_reason = "secondary_vad_failed"
            self._record_reconciliation_failure(
                conflict_error,
                plans,
                secondary_results=secondary_results,
                accumulator=accumulator,
                failure_reason=failure_reason,
            )
            raise

        try:
            reconciled = merge_reconciled_chunk_segments(
                primary_results,
                conflict_error=conflict_error,
                seam_bands=tuple(plan.band for plan in plans),
                secondary_results=secondary_results,
                duration_seconds=authoritative_duration_seconds,
            )
        except AmbiguousSegmentOverlapError as exc:
            self._record_reconciliation_failure(
                conflict_error,
                plans,
                secondary_results=secondary_results,
                accumulator=accumulator,
                failure_reason="secondary_merge_ambiguous",
            )
            raise InvalidTranscriptionResultError("chunk_seam_reconciliation_ambiguous") from exc
        except ChunkMergeError as exc:
            self._record_reconciliation_failure(
                conflict_error,
                plans,
                secondary_results=secondary_results,
                accumulator=accumulator,
                failure_reason="secondary_merge_invalid",
            )
            raise InvalidTranscriptionResultError("chunk_seam_reconciliation_invalid") from exc

        diagnostics = SeamReconciliationDiagnostics(
            implicated_seams=conflict_error.implicated_ownership_seams,
            secondary_window_boundaries=tuple(
                (plan.band.start_seconds, plan.band.end_seconds) for plan in plans
            ),
            removed_primary_candidates=reconciled.removed_primary_candidates,
            inserted_secondary_candidates=reconciled.inserted_secondary_candidates,
            speech_intervals=tuple(accumulator.speech_intervals),
            vad_inference_seconds=accumulator.vad_inference_seconds,
            whisper_inference_seconds=accumulator.whisper_inference_seconds,
            secondary_inference_seconds=accumulator.total_inference_seconds,
            final_validation_succeeded=True,
            succeeded=True,
            failure_reason=None,
        )
        self._record_seam_reconciliation_diagnostics(diagnostics)
        self._log_seam_reconciliation(diagnostics)
        return reconciled.segments, accumulator.total_inference_seconds

    def _decode_reconciliation_plan(
        self,
        *,
        source_reader: wave.Wave_read,
        plan: CanonicalWavReconciliationPlan,
        sequence_number: int,
        model: WhisperModel,
        audio_duration_seconds: float,
        accumulator: _SeamDecodeAccumulator,
    ) -> ChunkTranscriptionResult:
        window_frame_count = plan.end_frame - plan.start_frame
        source_reader.setpos(plan.start_frame)
        pcm_frames = source_reader.readframes(window_frame_count)
        expected_bytes = window_frame_count * CANONICAL_WAV_SAMPLE_WIDTH_BYTES
        if len(pcm_frames) != expected_bytes:
            self._reject_result(
                rule="seam_reconciliation_source_truncated",
                audio_duration=audio_duration_seconds,
            )

        vad_before = accumulator.vad_inference_seconds
        whisper_before = accumulator.whisper_inference_seconds
        vad_started_at = time.monotonic()
        try:
            try:
                raw_speech_intervals = _bundled_silero_speech_timestamps(
                    pcm_frames,
                    self.vad_policy,
                )
            except Exception as exc:
                raise InvalidTranscriptionResultError(
                    "chunk_seam_reconciliation_vad_failed"
                ) from exc
        finally:
            accumulator.vad_inference_seconds += time.monotonic() - vad_started_at

        crop_plans = self._plan_secondary_speech_crops(
            raw_speech_intervals,
            window_frame_count=window_frame_count,
            audio_duration_seconds=audio_duration_seconds,
        )
        interval_diagnostics_start = len(accumulator.speech_intervals)
        for crop in crop_plans:
            accumulator.speech_intervals.append(
                SeamSpeechIntervalDiagnostics(
                    secondary_window_start=plan.band.start_seconds,
                    secondary_window_end=plan.band.end_seconds,
                    secondary_window_start_frame=plan.start_frame,
                    secondary_window_end_frame=plan.end_frame,
                    detected_unpadded_intervals_relative=tuple(
                        (
                            interval.start / CANONICAL_WAV_SAMPLE_RATE,
                            interval.end / CANONICAL_WAV_SAMPLE_RATE,
                        )
                        for interval in crop.detected_intervals
                    ),
                    detected_unpadded_intervals=tuple(
                        (
                            (plan.start_frame + interval.start) / CANONICAL_WAV_SAMPLE_RATE,
                            (plan.start_frame + interval.end) / CANONICAL_WAV_SAMPLE_RATE,
                        )
                        for interval in crop.detected_intervals
                    ),
                    padded_start_relative=crop.start / CANONICAL_WAV_SAMPLE_RATE,
                    padded_end_relative=crop.end / CANONICAL_WAV_SAMPLE_RATE,
                    padded_start=(plan.start_frame + crop.start) / CANONICAL_WAV_SAMPLE_RATE,
                    padded_end=(plan.start_frame + crop.end) / CANONICAL_WAV_SAMPLE_RATE,
                    cropped_duration=(crop.end - crop.start) / CANONICAL_WAV_SAMPLE_RATE,
                    raw_whisper_timestamps=(),
                    final_absolute_timestamps=(),
                    whisper_inference_seconds=0.0,
                )
            )
        try:
            temp_directory = Path(tempfile.mkdtemp(prefix="vietmeet-stt-seam-"))
        except OSError as exc:
            raise TemporaryAudioStorageError from exc
        anchored_segments: list[ChunkTranscriptSegment] = []
        try:
            for crop_index, crop in enumerate(crop_plans):
                crop_pcm_start = crop.start * CANONICAL_WAV_SAMPLE_WIDTH_BYTES
                crop_pcm_end = crop.end * CANONICAL_WAV_SAMPLE_WIDTH_BYTES
                crop_pcm_frames = pcm_frames[crop_pcm_start:crop_pcm_end]
                crop_frame_count = crop.end - crop.start
                expected_crop_bytes = crop_frame_count * CANONICAL_WAV_SAMPLE_WIDTH_BYTES
                if len(crop_pcm_frames) != expected_crop_bytes:
                    self._reject_result(
                        rule="seam_reconciliation_source_truncated",
                        audio_duration=audio_duration_seconds,
                    )

                secondary_path = temp_directory / f"speech-{crop_index}.wav"
                try:
                    with wave.open(str(secondary_path), "wb") as writer:
                        writer.setnchannels(CANONICAL_WAV_CHANNELS)
                        writer.setsampwidth(CANONICAL_WAV_SAMPLE_WIDTH_BYTES)
                        writer.setframerate(CANONICAL_WAV_SAMPLE_RATE)
                        writer.writeframes(crop_pcm_frames)
                except OSError as exc:
                    raise TemporaryAudioStorageError from exc

                crop_duration = crop_frame_count / CANONICAL_WAV_SAMPLE_RATE
                interval_diagnostics_index = interval_diagnostics_start + crop_index
                planned_interval_diagnostics = accumulator.speech_intervals[
                    interval_diagnostics_index
                ]
                raw_result, _info = self._transcribe_chunk(
                    model,
                    secondary_path,
                    crop_duration,
                    vad_enabled=False,
                )
                accumulator.whisper_inference_seconds += raw_result.inference_seconds
                raw_timestamps: list[tuple[float, float]] = []
                for raw_segment in raw_result.segments:
                    try:
                        raw_timestamps.append((float(raw_segment.start), float(raw_segment.end)))
                    except (TypeError, ValueError, OverflowError):
                        # Production validation below remains authoritative. A
                        # malformed diagnostic value must not replace its stable
                        # validation error with a conversion exception here.
                        continue
                accumulator.speech_intervals[interval_diagnostics_index] = replace(
                    planned_interval_diagnostics,
                    raw_whisper_timestamps=tuple(raw_timestamps),
                    whisper_inference_seconds=raw_result.inference_seconds,
                )
                validated_segments = self._validate_segments(
                    raw_result.segments,
                    crop_duration,
                    end_overrun_tolerance_seconds=CHUNK_END_OVERRUN_TOLERANCE_SECONDS,
                    log_chunk_boundary_adjustment=True,
                )
                if not validated_segments:
                    raise InvalidTranscriptionResultError(
                        "chunk_seam_reconciliation_empty_speech_decode"
                    )

                crop_offset_seconds = crop.start / CANONICAL_WAV_SAMPLE_RATE
                final_timestamps: list[tuple[float, float]] = []
                crop_segments: list[ChunkTranscriptSegment] = []
                timestamp_outside_detected_speech = False
                for segment in validated_segments:
                    relative_start = crop_offset_seconds + segment.start_time
                    relative_end = crop_offset_seconds + segment.end_time
                    segment_start_frame = crop.start + (
                        segment.start_time * CANONICAL_WAV_SAMPLE_RATE
                    )
                    segment_end_frame = crop.start + (segment.end_time * CANONICAL_WAV_SAMPLE_RATE)
                    if not self._segment_intersects_detected_speech(
                        segment_start_frame,
                        segment_end_frame,
                        crop.detected_intervals,
                    ):
                        timestamp_outside_detected_speech = True
                    absolute_start = plan.band.start_seconds + relative_start
                    absolute_end = plan.band.start_seconds + relative_end
                    final_timestamps.append((absolute_start, absolute_end))
                    crop_segments.append(
                        ChunkTranscriptSegment(
                            sequence_number=len(anchored_segments) + len(crop_segments),
                            start_time=relative_start,
                            end_time=relative_end,
                            text=segment.text,
                            confidence=segment.confidence,
                        )
                    )

                accumulator.speech_intervals[interval_diagnostics_index] = replace(
                    accumulator.speech_intervals[interval_diagnostics_index],
                    final_absolute_timestamps=tuple(final_timestamps),
                )
                if timestamp_outside_detected_speech:
                    raise InvalidTranscriptionResultError(
                        "chunk_seam_reconciliation_timestamp_outside_speech"
                    )
                anchored_segments.extend(crop_segments)
        finally:
            if not _cleanup_temp_directory(temp_directory):
                raise TemporaryAudioCleanupError

        window = CanonicalWavWindow(
            sequence_number=sequence_number,
            start_seconds=plan.band.start_seconds,
            end_seconds=plan.band.end_seconds,
            ownership=OwnershipInterval(
                plan.band.start_seconds,
                plan.band.end_seconds,
                includes_end=True,
            ),
        )
        return ChunkTranscriptionResult(
            window=window,
            segments=tuple(anchored_segments),
            inference_seconds=(
                accumulator.vad_inference_seconds
                - vad_before
                + accumulator.whisper_inference_seconds
                - whisper_before
            ),
        )

    def _record_reconciliation_failure(
        self,
        conflict_error: AmbiguousSegmentOverlapError,
        plans: Iterable[CanonicalWavReconciliationPlan],
        *,
        secondary_results: Iterable[ChunkTranscriptionResult] = (),
        accumulator: _SeamDecodeAccumulator | None = None,
        failure_reason: str,
    ) -> None:
        evidence = accumulator if accumulator is not None else _SeamDecodeAccumulator()
        inserted = tuple(
            candidate
            for result in secondary_results
            for candidate in self._diagnostic_absolute_candidates(result)
        )
        diagnostics = SeamReconciliationDiagnostics(
            implicated_seams=conflict_error.implicated_ownership_seams,
            secondary_window_boundaries=tuple(
                (plan.band.start_seconds, plan.band.end_seconds) for plan in plans
            ),
            removed_primary_candidates=tuple(
                {
                    (candidate.chunk_sequence_number, candidate.source_sequence_number): candidate
                    for conflict in conflict_error.conflicts
                    for candidate in (conflict.left, conflict.right)
                }.values()
            ),
            inserted_secondary_candidates=inserted,
            speech_intervals=tuple(evidence.speech_intervals),
            vad_inference_seconds=evidence.vad_inference_seconds,
            whisper_inference_seconds=evidence.whisper_inference_seconds,
            secondary_inference_seconds=evidence.total_inference_seconds,
            final_validation_succeeded=False,
            succeeded=False,
            failure_reason=failure_reason,
        )
        self._record_seam_reconciliation_diagnostics(diagnostics)
        self._log_seam_reconciliation(diagnostics)

    @staticmethod
    def _diagnostic_absolute_candidates(
        result: ChunkTranscriptionResult,
    ) -> tuple[AbsoluteRawTranscriptSegment, ...]:
        window = result.window
        return tuple(
            AbsoluteRawTranscriptSegment(
                chunk_sequence_number=window.sequence_number,
                source_sequence_number=segment.sequence_number,
                start_time=window.start_seconds + segment.start_time,
                end_time=window.start_seconds + segment.end_time,
                text=segment.text,
                confidence=segment.confidence,
                decode_edge_distance=min(
                    segment.start_time + (segment.end_time - segment.start_time) / 2,
                    window.duration_seconds
                    - (segment.start_time + (segment.end_time - segment.start_time) / 2),
                ),
            )
            for segment in result.segments
        )

    @staticmethod
    def _log_seam_reconciliation(diagnostics: SeamReconciliationDiagnostics) -> None:
        log = logger.info if diagnostics.succeeded else logger.warning
        log(
            "Chunk seam reconciliation seams=%s windows=%s removed=%s inserted=%s "
            "speech_intervals=%s vad_inference_seconds=%s whisper_inference_seconds=%s "
            "secondary_inference_seconds=%s final_validation_succeeded=%s "
            "succeeded=%s failure_reason=%s",
            diagnostics.implicated_seams,
            diagnostics.secondary_window_boundaries,
            tuple(
                (candidate.chunk_sequence_number, candidate.source_sequence_number)
                for candidate in diagnostics.removed_primary_candidates
            ),
            tuple(
                (candidate.chunk_sequence_number, candidate.source_sequence_number)
                for candidate in diagnostics.inserted_secondary_candidates
            ),
            len(diagnostics.speech_intervals),
            diagnostics.vad_inference_seconds,
            diagnostics.whisper_inference_seconds,
            diagnostics.secondary_inference_seconds,
            diagnostics.final_validation_succeeded,
            diagnostics.succeeded,
            diagnostics.failure_reason,
        )

    def _validate_empty_vad_chunk(self, info: object, duration_seconds: float) -> None:
        duration_after_vad_value = self._model_info_attribute(
            info,
            "duration_after_vad",
            MISSING_MODEL_INFO,
        )
        if duration_after_vad_value is MISSING_MODEL_INFO:
            self._reject_result(
                rule="duration_after_vad_missing",
                audio_duration=duration_seconds,
            )
        try:
            duration_after_vad = self._float_like(duration_after_vad_value)
        except Exception as exc:
            self._log_invalid_result(
                rule="duration_after_vad_unsupported_type",
                audio_duration=duration_seconds,
            )
            raise InvalidTranscriptionResultError("duration_after_vad_unsupported_type") from exc
        if not math.isfinite(duration_after_vad):
            self._reject_result(
                rule="duration_after_vad_not_finite",
                audio_duration=duration_seconds,
            )
        if duration_after_vad < 0:
            self._reject_result(
                rule="duration_after_vad_negative",
                audio_duration=duration_seconds,
            )
        if duration_after_vad > VAD_NO_SPEECH_TOLERANCE_SECONDS:
            raise EmptyTranscriptionError("all_segments_empty")

    def _transcribe_with_vad(
        self,
        audio_path: Path,
        duration_seconds: float,
    ) -> tuple[RawTranscriptionResult, object]:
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
                vad_filter=True,
                word_timestamps=False,
                vad_parameters={
                    "threshold": self.vad_policy.threshold,
                    "min_speech_duration_ms": self.vad_policy.min_speech_duration_ms,
                    "min_silence_duration_ms": self.vad_policy.min_silence_duration_ms,
                    "speech_pad_ms": self.vad_policy.speech_pad_ms,
                },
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
            info_language = self._model_info_attribute(info, "language", self.language)
            info_language_probability = self._model_info_attribute(
                info,
                "language_probability",
                None,
            )
        except SpeechToTextError:
            raise
        except Exception as exc:
            raise TranscriptionInferenceError from exc
        inference_seconds = time.monotonic() - started_at
        self._record_model_call_seconds(inference_seconds)

        return (
            RawTranscriptionResult(
                language=info_language,
                language_probability=info_language_probability,
                duration_seconds=duration_seconds,
                segments=segments,
                inference_seconds=inference_seconds,
            ),
            info,
        )

    def _validated_no_speech_result(
        self,
        raw_result: RawTranscriptionResult,
        info: object,
        duration_seconds: float,
    ) -> TranscriptionResult:
        duration_after_vad_value = self._model_info_attribute(
            info,
            "duration_after_vad",
            MISSING_MODEL_INFO,
        )
        if duration_after_vad_value is MISSING_MODEL_INFO:
            self._reject_result(
                rule="duration_after_vad_missing",
                audio_duration=duration_seconds,
            )
        try:
            duration_after_vad = self._float_like(duration_after_vad_value)
        except Exception as exc:
            self._log_invalid_result(
                rule="duration_after_vad_unsupported_type",
                audio_duration=duration_seconds,
            )
            raise InvalidTranscriptionResultError("duration_after_vad_unsupported_type") from exc
        if not math.isfinite(duration_after_vad):
            self._reject_result(
                rule="duration_after_vad_not_finite",
                audio_duration=duration_seconds,
            )
        if duration_after_vad < 0:
            self._reject_result(
                rule="duration_after_vad_negative",
                audio_duration=duration_seconds,
            )
        if duration_after_vad > VAD_NO_SPEECH_TOLERANCE_SECONDS:
            raise EmptyTranscriptionError("all_segments_empty")

        language = self._validate_language(self.language, duration_seconds)
        probability = self._optional_probability(
            raw_result.language_probability,
            duration_seconds,
        )
        return TranscriptionResult(
            language=language,
            language_probability=probability,
            duration_seconds=duration_seconds,
            segments=[],
            inference_seconds=raw_result.inference_seconds,
            outcome=TranscriptionOutcome.NO_SPEECH,
        )

    @staticmethod
    def _model_info_attribute(info: object, name: str, default: object) -> object:
        try:
            return getattr(info, name, default)
        except Exception as exc:
            raise TranscriptionInferenceError from exc

    def _validate_language(self, raw_language: object, duration_seconds: float) -> str:
        if raw_language is None:
            raw_language = self.language
        if type(raw_language) is not str:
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
        return language

    def _optional_probability(
        self,
        value: object,
        duration_seconds: float,
    ) -> float | None:
        if value is None:
            return None
        try:
            probability = self._float_like(value)
        except Exception as exc:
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
        *,
        end_overrun_tolerance_seconds: float = DURATION_TOLERANCE_SECONDS,
        log_chunk_boundary_adjustment: bool = False,
    ) -> list[TranscriptSegmentResult]:
        segments_to_validate = list(model_segments)
        final_nonempty_segment_index: int | None = None
        if log_chunk_boundary_adjustment:
            for candidate_index, candidate in enumerate(segments_to_validate):
                candidate_text = getattr(candidate, "text", None)
                if type(candidate_text) is str and WHITESPACE.sub(" ", candidate_text).strip():
                    final_nonempty_segment_index = candidate_index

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
        for segment_index, segment in enumerate(segments_to_validate):
            raw_text = getattr(segment, "text", None)
            raw_text_length = len(raw_text) if type(raw_text) is str else None
            if type(raw_text) is not str or "\x00" in raw_text:
                rule = "text_unsupported_type" if type(raw_text) is not str else "text_null_byte"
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
            except Exception as exc:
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
            except Exception as exc:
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
            end_was_clamped = False
            if end > duration_seconds:
                overrun_seconds = end - duration_seconds
                is_correctable_final_segment = (
                    not log_chunk_boundary_adjustment
                    or segment_index == final_nonempty_segment_index
                )
                effective_tolerance_seconds = (
                    end_overrun_tolerance_seconds if is_correctable_final_segment else 0.0
                )
                allowed_end = duration_seconds + effective_tolerance_seconds
                within_tolerance = end <= allowed_end
                clamped = within_tolerance and duration_seconds > start
                if log_chunk_boundary_adjustment:
                    self._log_chunk_timestamp_boundary(
                        raw_end_seconds=end,
                        authoritative_boundary_seconds=duration_seconds,
                        overrun_seconds=overrun_seconds,
                        clamped=clamped,
                    )
                if not within_tolerance:
                    self._reject_result(
                        rule="end_beyond_duration_tolerance",
                        duration_tolerance_seconds=effective_tolerance_seconds,
                        **diagnostic,
                    )
                if duration_seconds <= start:
                    self._reject_result(
                        rule="duration_clamp_not_after_start",
                        **diagnostic,
                    )
                end = duration_seconds
                end_was_clamped = True
            if (
                log_chunk_boundary_adjustment
                and end_was_clamped
                and previous_start is not None
                and previous_end is not None
                and start == previous_start
                and end == previous_end
            ):
                self._reject_result(
                    rule="chunk_clamp_duplicate_interval",
                    **diagnostic,
                )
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

    @staticmethod
    def _log_chunk_timestamp_boundary(
        *,
        raw_end_seconds: float,
        authoritative_boundary_seconds: float,
        overrun_seconds: float,
        clamped: bool,
    ) -> None:
        log = logger.info if clamped else logger.warning
        log(
            (
                "Chunk timestamp boundary raw_end_seconds=%s "
                "authoritative_boundary_seconds=%s overrun_seconds=%s clamped=%s"
            ),
            raw_end_seconds,
            authoritative_boundary_seconds,
            overrun_seconds,
            clamped,
        )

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
        duration_tolerance_seconds: float = DURATION_TOLERANCE_SECONDS,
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
            duration_tolerance_seconds=duration_tolerance_seconds,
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
        duration_tolerance_seconds: float = DURATION_TOLERANCE_SECONDS,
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
            duration_tolerance_seconds,
            raw_text_length,
            normalized_text_length,
            rule,
            self.model_size,
            runtime.device if runtime else self._configured_device,
            runtime.compute_type if runtime else self._configured_compute_type,
        )
