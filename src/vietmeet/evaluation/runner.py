import json
import math
import statistics
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from vietmeet.evaluation.artifacts import write_run_artifacts
from vietmeet.evaluation.manifest import EvaluationSample, load_manifest
from vietmeet.evaluation.metadata import collect_environment_metadata
from vietmeet.evaluation.metrics import (
    NormalizedTextPair,
    calculate_corpus_metrics,
    calculate_pair_metrics,
)
from vietmeet.evaluation.normalization import (
    normalize_punctuation,
    normalize_semantic_numbers,
    normalize_strict,
)
from vietmeet.evaluation.timestamps import TimestampValidationResult, validate_timestamps
from vietmeet.stt.contracts import ChunkPolicy, TranscriptionOutcome, VadPolicy
from vietmeet.stt.whisper_service import (
    RawTranscriptionResult,
    RawTranscriptSegmentResult,
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionResult,
)


class EvaluationTranscriber(Protocol):
    def transcribe_for_evaluation(
        self,
        audio_path: Path,
        duration_seconds: float,
    ) -> RawTranscriptionResult: ...


class EnhancedEvaluationTranscriber(Protocol):
    def transcribe(self, audio_path: Path, duration_seconds: float) -> TranscriptionResult: ...


class AudioDurationUnavailableError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class EvaluationConfig:
    manifest: Path
    model_size: str
    device: str
    compute_type: str
    language: str
    beam_size: int
    dataset_version: str
    output_directory: Path
    fail_on_invalid_timestamps: bool = False
    duration_tolerance_seconds: float = 0.5
    overlap_warning_seconds: float = 0.1
    vad_enabled: bool = False
    vad_threshold: float = 0.5
    vad_min_speech_duration_ms: int = 0
    vad_min_silence_duration_ms: int = 2000
    vad_speech_pad_ms: int = 400
    chunking_enabled: bool = False
    max_chunk_seconds: float = 300
    chunk_overlap_seconds: float = 5

    @property
    def enhanced_mode_enabled(self) -> bool:
        return self.vad_enabled or self.chunking_enabled

    @property
    def vad_policy(self) -> VadPolicy:
        return VadPolicy(
            enabled=self.vad_enabled,
            threshold=self.vad_threshold,
            min_speech_duration_ms=self.vad_min_speech_duration_ms,
            min_silence_duration_ms=self.vad_min_silence_duration_ms,
            speech_pad_ms=self.vad_speech_pad_ms,
        )

    @property
    def chunk_policy(self) -> ChunkPolicy:
        return ChunkPolicy(
            enabled=self.chunking_enabled,
            max_chunk_seconds=self.max_chunk_seconds,
            overlap_seconds=self.chunk_overlap_seconds,
        )

    def validate(self) -> None:
        if (
            not self.model_size.strip()
            or not self.language.strip()
            or not self.dataset_version.strip()
        ):
            raise ValueError("Model, language, and dataset version must be non-empty.")
        if self.device not in {"auto", "cpu", "cuda"}:
            raise ValueError("Unsupported device.")
        if self.compute_type not in {"auto", "float16", "int8", "int8_float16", "float32"}:
            raise ValueError("Unsupported compute type.")
        if self.beam_size < 1:
            raise ValueError("Beam size must be positive.")
        if (
            not math.isfinite(self.duration_tolerance_seconds)
            or self.duration_tolerance_seconds < 0
            or not math.isfinite(self.overlap_warning_seconds)
            or self.overlap_warning_seconds < 0
        ):
            raise ValueError("Timestamp tolerances must be finite and non-negative.")
        _ = self.vad_policy
        _ = self.chunk_policy


@dataclass(frozen=True, slots=True)
class EvaluationRunResult:
    run_id: str
    run_directory: Path
    summary: dict[str, object]
    exit_code: int


@dataclass(slots=True)
class _EvaluatedSample:
    sample: EvaluationSample
    record: dict[str, object]
    text_pair: NormalizedTextPair | None
    duration_seconds: float | None
    inference_seconds: float | None
    latency_seconds: float | None
    invalid_timestamps: bool


DurationResolver = Callable[[Path], float]


def probe_audio_duration(audio_path: Path) -> float:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,duration",
        "-of",
        "json",
        str(audio_path),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            check=False,
            shell=False,
            timeout=30,
        )
        if result.returncode != 0:
            raise AudioDurationUnavailableError
        payload = json.loads(result.stdout)
        duration: object = payload.get("format", {}).get("duration")
        if duration is None:
            audio_stream = next(
                stream
                for stream in payload.get("streams", [])
                if stream.get("codec_type") == "audio"
            )
            duration = audio_stream.get("duration")
        parsed = float(duration)  # type: ignore[arg-type]
        if not math.isfinite(parsed) or parsed <= 0:
            raise AudioDurationUnavailableError
        return parsed
    except (
        AudioDurationUnavailableError,
        FileNotFoundError,
        PermissionError,
        subprocess.SubprocessError,
        json.JSONDecodeError,
        KeyError,
        StopIteration,
        TypeError,
        ValueError,
        AttributeError,
        OSError,
    ) as exc:
        raise AudioDurationUnavailableError from exc


def _base_sample_record(
    sample: EvaluationSample,
    duration_seconds: float | None,
) -> dict[str, object]:
    return {
        "sample_id": sample.sample_id,
        "audio_path": sample.audio_path_display,
        "reference_text": sample.reference_text,
        "category": sample.category,
        "duration_seconds": duration_seconds,
        "speaker_count": sample.speaker_count,
        "accent": sample.accent,
        "noise_level": sample.noise_level,
        "domain": sample.domain,
        "contains_technical_terms": sample.contains_technical_terms,
        "notes": sample.notes,
    }


def _safe_failure(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, SpeechToTextError):
        return exc.category, exc.safe_message
    if isinstance(exc, AudioDurationUnavailableError):
        return "audio_duration_unavailable", "The audio duration could not be determined."
    return "unexpected_inference_error", "The sample could not be evaluated."


def _inference_seconds(reported: object, elapsed: float) -> float:
    if isinstance(reported, (int, float)) and not isinstance(reported, bool):
        parsed = float(reported)
        if math.isfinite(parsed) and parsed >= 0:
            return parsed
    return elapsed


def _hypothesis_from_segments(segments: Sequence[object]) -> str:
    texts = [getattr(segment, "text", None) for segment in segments]
    return " ".join(text.strip() for text in texts if isinstance(text, str) and text.strip())


def _adapt_enhanced_result(result: TranscriptionResult) -> RawTranscriptionResult:
    """Retain production-validated absolute timestamps for existing evaluation checks."""

    return RawTranscriptionResult(
        language=result.language,
        language_probability=result.language_probability,
        duration_seconds=result.duration_seconds or 0.0,
        segments=[
            RawTranscriptSegmentResult(
                sequence_number=segment.sequence_number,
                start=segment.start_time,
                end=segment.end_time,
                text=segment.text,
            )
            for segment in result.segments
        ],
        inference_seconds=result.inference_seconds,
    )


def _enhanced_diagnostics(
    result: TranscriptionResult,
    *,
    vad_policy: VadPolicy,
    chunk_policy: ChunkPolicy,
) -> dict[str, object]:
    return {
        "outcome": str(result.outcome),
        "vad": {
            "enabled": vad_policy.enabled,
            "threshold": vad_policy.threshold,
            "min_speech_duration_ms": vad_policy.min_speech_duration_ms,
            "min_silence_duration_ms": vad_policy.min_silence_duration_ms,
            "speech_pad_ms": vad_policy.speech_pad_ms,
        },
        "chunking": {
            "enabled": chunk_policy.enabled,
            "max_chunk_seconds": chunk_policy.max_chunk_seconds,
            "overlap_seconds": chunk_policy.overlap_seconds,
        },
        "absolute_merged_timestamps": [
            {
                "sequence_number": segment.sequence_number,
                "start_time": segment.start_time,
                "end_time": segment.end_time,
            }
            for segment in result.segments
        ],
    }


def _evaluate_sample(
    sample: EvaluationSample,
    *,
    transcriber: EvaluationTranscriber,
    duration_resolver: DurationResolver,
    duration_tolerance_seconds: float,
    overlap_warning_seconds: float,
    enhanced_mode: bool = False,
    vad_policy: VadPolicy | None = None,
    chunk_policy: ChunkPolicy | None = None,
) -> _EvaluatedSample:
    duration_seconds = sample.duration_seconds
    if duration_seconds is None:
        try:
            duration_seconds = duration_resolver(sample.audio_path)
        except Exception as exc:
            safe_exc = (
                exc
                if isinstance(exc, AudioDurationUnavailableError)
                else AudioDurationUnavailableError()
            )
            error_code, error_message = _safe_failure(safe_exc)
            record = {
                **_base_sample_record(sample, None),
                "status": "failed",
                "inference_seconds": None,
                "latency_seconds": None,
                "error_code": error_code,
                "error_message": error_message,
                "timestamp_validation": None,
            }
            return _EvaluatedSample(sample, record, None, None, None, None, False)

    started_at = time.monotonic()
    try:
        if enhanced_mode:
            enhanced_result = transcriber.transcribe(sample.audio_path, duration_seconds)
            result = _adapt_enhanced_result(enhanced_result)
        else:
            result = transcriber.transcribe_for_evaluation(sample.audio_path, duration_seconds)
    except Exception as exc:
        elapsed = time.monotonic() - started_at
        error_code, error_message = _safe_failure(exc)
        record = {
            **_base_sample_record(sample, duration_seconds),
            "status": "failed",
            "inference_seconds": None,
            "latency_seconds": elapsed,
            "error_code": error_code,
            "error_message": error_message,
            "timestamp_validation": None,
        }
        return _EvaluatedSample(
            sample,
            record,
            None,
            duration_seconds,
            None,
            elapsed,
            False,
        )

    elapsed = time.monotonic() - started_at
    inference_seconds = _inference_seconds(result.inference_seconds, elapsed)
    if (
        enhanced_mode
        and enhanced_result.outcome is TranscriptionOutcome.NO_SPEECH
        and not result.segments
    ):
        timestamp_validation = TimestampValidationResult(errors=[], warnings=[])
    else:
        timestamp_validation = validate_timestamps(
            result.segments,
            duration_seconds,
            duration_tolerance_seconds=duration_tolerance_seconds,
            overlap_warning_seconds=overlap_warning_seconds,
        )
    hypothesis = _hypothesis_from_segments(result.segments)
    pair = NormalizedTextPair(
        strict_reference=normalize_strict(sample.reference_text),
        strict_hypothesis=normalize_strict(hypothesis),
        normalized_reference=normalize_punctuation(sample.reference_text),
        normalized_hypothesis=normalize_punctuation(hypothesis),
        semantic_normalized_reference=normalize_semantic_numbers(sample.reference_text),
        semantic_normalized_hypothesis=normalize_semantic_numbers(hypothesis),
    )
    metrics = calculate_pair_metrics(pair).as_dict()
    record: dict[str, object] = {
        **_base_sample_record(sample, duration_seconds),
        "status": "success",
        "inference_seconds": inference_seconds,
        "latency_seconds": elapsed,
        "hypothesis_text": hypothesis,
        "strict_reference": pair.strict_reference,
        "strict_hypothesis": pair.strict_hypothesis,
        "normalized_reference": pair.normalized_reference,
        "normalized_hypothesis": pair.normalized_hypothesis,
        "semantic_normalized_reference": pair.semantic_normalized_reference,
        "semantic_normalized_hypothesis": pair.semantic_normalized_hypothesis,
        **metrics,
        "timestamp_validation": timestamp_validation.as_dict(),
        "error_code": None,
        "error_message": None,
    }
    if enhanced_mode:
        assert vad_policy is not None
        assert chunk_policy is not None
        record["mode_diagnostics"] = _enhanced_diagnostics(
            enhanced_result,
            vad_policy=vad_policy,
            chunk_policy=chunk_policy,
        )
    return _EvaluatedSample(
        sample,
        record,
        pair,
        duration_seconds,
        inference_seconds,
        elapsed,
        not timestamp_validation.is_valid,
    )


def _summarize(samples: list[_EvaluatedSample]) -> dict[str, object]:
    successful = [sample for sample in samples if sample.text_pair is not None]
    failed_count = len(samples) - len(successful)
    invalid_count = sum(sample.invalid_timestamps for sample in samples)
    metrics = calculate_corpus_metrics(
        [sample.text_pair for sample in successful if sample.text_pair is not None]
    ).as_dict()
    inference_durations = [
        sample.inference_seconds for sample in samples if sample.inference_seconds is not None
    ]
    sample_latencies = [
        sample.latency_seconds for sample in samples if sample.latency_seconds is not None
    ]
    total_audio_duration = sum(
        sample.duration_seconds for sample in samples if sample.duration_seconds is not None
    )
    inference_audio_duration = sum(
        sample.duration_seconds
        for sample in samples
        if sample.duration_seconds is not None and sample.inference_seconds is not None
    )
    total_inference_duration = sum(inference_durations)
    return {
        "sample_count": len(samples),
        "successful_sample_count": len(successful),
        "failed_sample_count": failed_count,
        "invalid_timestamp_sample_count": invalid_count,
        **metrics,
        "total_audio_duration_seconds": total_audio_duration,
        "total_inference_duration_seconds": total_inference_duration,
        "mean_sample_latency_seconds": (
            statistics.fmean(sample_latencies) if sample_latencies else None
        ),
        "median_sample_latency_seconds": (
            statistics.median(sample_latencies) if sample_latencies else None
        ),
        "real_time_factor": (
            total_inference_duration / inference_audio_duration
            if inference_audio_duration
            else None
        ),
    }


def _run_id() -> str:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}_{uuid4().hex[:8]}"


def evaluate_stt(
    config: EvaluationConfig,
    *,
    transcriber: EvaluationTranscriber | None = None,
    duration_resolver: DurationResolver = probe_audio_duration,
) -> EvaluationRunResult:
    """Evaluate a manifest without importing or invoking production persistence."""

    config.validate()
    samples = load_manifest(
        config.manifest,
        allow_empty_reference=config.enhanced_mode_enabled,
    )
    run_id = _run_id()
    timestamp_utc = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    project_root = Path(__file__).resolve().parents[1]
    environment = collect_environment_metadata(project_root)
    vad_policy = config.vad_policy
    chunk_policy = config.chunk_policy
    if transcriber is not None:
        service: EvaluationTranscriber | EnhancedEvaluationTranscriber = transcriber
    elif config.enhanced_mode_enabled:
        service = SpeechToTextService(
            model_size=config.model_size,
            device=config.device,
            compute_type=config.compute_type,
            language=config.language,
            beam_size=config.beam_size,
            vad_policy=vad_policy,
            chunk_policy=chunk_policy,
        )
    else:
        service = SpeechToTextService(
            model_size=config.model_size,
            device=config.device,
            compute_type=config.compute_type,
            language=config.language,
            beam_size=config.beam_size,
        )
    evaluated = [
        _evaluate_sample(
            sample,
            transcriber=service,
            duration_resolver=duration_resolver,
            duration_tolerance_seconds=config.duration_tolerance_seconds,
            overlap_warning_seconds=config.overlap_warning_seconds,
            enhanced_mode=config.enhanced_mode_enabled,
            vad_policy=vad_policy,
            chunk_policy=chunk_policy,
        )
        for sample in samples
    ]

    run_directory = config.output_directory.expanduser().resolve() / run_id
    run_directory.mkdir(parents=True, exist_ok=False)
    runtime = getattr(service, "runtime", None)
    configured = {
        "run_id": run_id,
        "timestamp_utc": timestamp_utc,
        "environment": environment,
        "dataset": {
            "version": config.dataset_version,
            "manifest_name": config.manifest.name,
            "sample_count": len(samples),
            "categories": sorted({sample.category for sample in samples}),
        },
        "model": {
            "model_size": config.model_size,
            "device": config.device,
            "compute_type": config.compute_type,
            "runtime_device": getattr(runtime, "device", None),
            "runtime_compute_type": getattr(runtime, "compute_type", None),
            "language": config.language,
            "beam_size": config.beam_size,
        },
        "inference_parameters": {
            "language": config.language,
            "beam_size": config.beam_size,
            "vad_filter": vad_policy.enabled,
            "word_timestamps": False,
        },
        "timestamp_validation": {
            "duration_tolerance_seconds": config.duration_tolerance_seconds,
            "overlap_warning_seconds": config.overlap_warning_seconds,
            "timestamps_are_modified": config.enhanced_mode_enabled,
            "fail_on_invalid_timestamps": config.fail_on_invalid_timestamps,
        },
    }
    if config.enhanced_mode_enabled:
        configured["enhanced_mode"] = {
            "vad": {
                "enabled": vad_policy.enabled,
                "threshold": vad_policy.threshold,
                "min_speech_duration_ms": vad_policy.min_speech_duration_ms,
                "min_silence_duration_ms": vad_policy.min_silence_duration_ms,
                "speech_pad_ms": vad_policy.speech_pad_ms,
            },
            "chunking": {
                "enabled": chunk_policy.enabled,
                "max_chunk_seconds": chunk_policy.max_chunk_seconds,
                "overlap_seconds": chunk_policy.overlap_seconds,
            },
        }
    category_metrics = {
        category: _summarize([sample for sample in evaluated if sample.sample.category == category])
        for category in sorted({sample.category for sample in samples})
    }
    aggregate_metrics = _summarize(evaluated)
    summary: dict[str, object] = {
        "run_id": run_id,
        "sample_count": len(samples),
        "aggregate_metrics": aggregate_metrics,
        "category_metrics": category_metrics,
    }
    write_run_artifacts(
        run_directory,
        config=configured,
        summary=summary,
        samples=[sample.record for sample in evaluated],
    )

    invalid_count = int(aggregate_metrics["invalid_timestamp_sample_count"])
    successful_count = int(aggregate_metrics["successful_sample_count"])
    exit_code = 0
    if config.fail_on_invalid_timestamps and invalid_count:
        exit_code = 4
    elif not successful_count:
        exit_code = 5
    return EvaluationRunResult(run_id, run_directory, summary, exit_code)
