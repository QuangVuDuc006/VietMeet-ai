"""Deterministic performance summaries and process-tree resource sampling."""

from __future__ import annotations

import hashlib
import importlib
import math
import statistics
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Protocol

from evaluation.real_meeting.hashing import canonical_json_bytes

_NVML_OPTIONAL_EXTRA = "benchmark-gpu"


class ResourceSamplingError(RuntimeError):
    """Raised when required process resource sampling becomes incomplete."""


class _MemoryInfo(Protocol):
    rss: int


class ProcessHandle(Protocol):
    pid: int

    def memory_info(self) -> _MemoryInfo: ...

    def children(self, *, recursive: bool) -> Sequence[ProcessHandle]: ...


class VramCollector(Protocol):
    def __call__(self, pids: tuple[int, ...]) -> int: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class MetricUnavailable:
    code: str
    optional_extra: str | None = None


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    monotonic_ns: int
    rss_bytes: int
    vram_bytes: int | None
    vram_unavailable: MetricUnavailable | None


@dataclass(frozen=True, slots=True)
class ResourceSamplingSummary:
    sample_count: int
    peak_rss_bytes: int
    peak_vram_bytes: int | None
    vram_unavailable: MetricUnavailable | None


@dataclass(frozen=True, slots=True)
class PercentileSummary:
    p50: float | None
    p90: float | None
    maximum: float | None


def _require_identifier(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_positive_float(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite positive number")
    converted = float(value)
    if not math.isfinite(converted) or converted <= 0.0:
        raise ValueError(f"{field_name} must be a finite positive number")
    return converted


def _require_optional_positive_float(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    return _require_positive_float(value, field_name)


@dataclass(frozen=True, slots=True)
class PerformanceObservation:
    meeting_id: str
    repetition: int
    succeeded: bool
    audio_seconds: float | None = None
    model_call_seconds: float | None = None
    stt_wall_seconds: float | None = None
    job_e2e_seconds: float | None = None
    failure_code: str | None = None

    def __post_init__(self) -> None:
        _require_identifier(self.meeting_id, "meeting_id")
        if (
            isinstance(self.repetition, bool)
            or not isinstance(self.repetition, int)
            or self.repetition < 0
        ):
            raise ValueError("repetition must be a non-negative integer")
        if not isinstance(self.succeeded, bool):
            raise ValueError("succeeded must be a boolean")

        numeric_fields = (
            "audio_seconds",
            "model_call_seconds",
            "stt_wall_seconds",
            "job_e2e_seconds",
        )
        for field_name in numeric_fields:
            value = _require_optional_positive_float(getattr(self, field_name), field_name)
            object.__setattr__(self, field_name, value)

        if self.succeeded:
            if any(getattr(self, field_name) is None for field_name in numeric_fields):
                raise ValueError("successful observations require all audio and timing fields")
            if self.failure_code is not None:
                raise ValueError("successful observations cannot have failure_code")
        else:
            _require_identifier(self.failure_code, "failure_code")


@dataclass(frozen=True, slots=True)
class PerformanceSummary:
    meeting_count: int
    included_meeting_count: int
    excluded_meeting_count: int
    excluded_meeting_ids: tuple[str, ...]
    corpus_rtf: float | None
    per_meeting_rtf: PercentileSummary
    model_call_seconds: PercentileSummary
    stt_wall_seconds: PercentileSummary
    job_e2e_seconds: PercentileSummary


@dataclass(frozen=True, slots=True)
class PredictionDigest:
    repetition: int
    canonical_hash: str

    def __post_init__(self) -> None:
        if (
            isinstance(self.repetition, bool)
            or not isinstance(self.repetition, int)
            or self.repetition < 0
        ):
            raise ValueError("repetition must be a non-negative integer")
        if (
            not isinstance(self.canonical_hash, str)
            or len(self.canonical_hash) != 64
            or any(character not in "0123456789abcdef" for character in self.canonical_hash)
        ):
            raise ValueError("canonical_hash must be a lowercase SHA-256 hex digest")

    @classmethod
    def from_prediction(cls, repetition: int, prediction: object) -> PredictionDigest:
        canonical = _canonical_prediction(prediction)
        try:
            payload = canonical_json_bytes(canonical)
        except (TypeError, ValueError) as error:
            raise ValueError("prediction must be finite JSON-compatible data") from error
        return cls(repetition=repetition, canonical_hash=hashlib.sha256(payload).hexdigest())


@dataclass(frozen=True, slots=True)
class DeterminismReport:
    deterministic: bool
    canonical_hash: str
    mismatched_repetitions: tuple[int, ...]
    run_count: int


_IGNORED_METADATA_KEYS = frozenset(
    {
        "clock_ns",
        "created_at",
        "creation_timestamp",
        "generated_at",
        "job_e2e_seconds",
        "model_call_seconds",
        "monotonic_ns",
        "peak_rss_bytes",
        "peak_vram_bytes",
        "resource_samples",
        "resource_snapshot",
        "resources",
        "rss_bytes",
        "stt_wall_seconds",
        "vram_bytes",
        "wall_clock_ns",
    }
)


def _is_ignored_metadata_key(key: str) -> bool:
    return (
        key in _IGNORED_METADATA_KEYS
        or key == "path"
        or key.endswith("_path")
        or key.startswith("resource_")
    )


def _canonical_prediction(value: object) -> object:
    if isinstance(value, Mapping):
        canonical: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("prediction object keys must be strings")
            if not _is_ignored_metadata_key(key):
                canonical[key] = _canonical_prediction(item)
        return canonical
    if isinstance(value, (list, tuple)):
        return [_canonical_prediction(item) for item in value]
    return value


class _NvmlVramCollector:
    def __init__(self, module: ModuleType) -> None:
        self._module = module
        self._module.nvmlInit()

    def __call__(self, pids: tuple[int, ...]) -> int:
        target_pids = set(pids)
        total = 0
        for device_index in range(self._module.nvmlDeviceGetCount()):
            handle = self._module.nvmlDeviceGetHandleByIndex(device_index)
            processes = self._module.nvmlDeviceGetComputeRunningProcesses(handle)
            for process in processes:
                if process.pid in target_pids:
                    used = process.usedGpuMemory
                    if isinstance(used, bool) or not isinstance(used, int) or used < 0:
                        raise ValueError("NVML returned an invalid VRAM byte count")
                    total += used
        return total

    def close(self) -> None:
        self._module.nvmlShutdown()


def _load_nvml_vram_collector() -> VramCollector:
    module = importlib.import_module("pynvml")
    return _NvmlVramCollector(module)


def _collect_process(pid: int) -> ProcessHandle:
    psutil = importlib.import_module("psutil")
    return psutil.Process(pid)


class ResourceSampler:
    """Sample aggregate root-and-descendant RSS and optional process VRAM."""

    def __init__(
        self,
        pid: int,
        interval_seconds: float = 0.1,
        *,
        process_collector: Callable[[int], ProcessHandle] = _collect_process,
        clock_ns: Callable[[], int] = time.monotonic_ns,
        nvml_loader: Callable[[], VramCollector] = _load_nvml_vram_collector,
    ) -> None:
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError("pid must be a positive integer")
        self._interval_seconds = _require_positive_float(interval_seconds, "interval_seconds")
        if not callable(process_collector):
            raise ValueError("process_collector must be callable")
        if not callable(clock_ns):
            raise ValueError("clock_ns must be callable")
        if not callable(nvml_loader):
            raise ValueError("nvml_loader must be callable")

        self._pid = pid
        self._process_collector = process_collector
        self._clock_ns = clock_ns
        self._snapshots: list[ResourceSnapshot] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._process_sampling_failed = False
        try:
            self._vram_collector: VramCollector | None = nvml_loader()
            self._vram_unavailable: MetricUnavailable | None = None
        except (ImportError, ModuleNotFoundError):
            self._vram_collector = None
            self._vram_unavailable = MetricUnavailable(
                code="optional_dependency_unavailable",
                optional_extra=_NVML_OPTIONAL_EXTRA,
            )
        except Exception:
            self._vram_collector = None
            self._vram_unavailable = MetricUnavailable(
                code="collector_initialization_failed",
                optional_extra=_NVML_OPTIONAL_EXTRA,
            )

    @property
    def snapshots(self) -> tuple[ResourceSnapshot, ...]:
        with self._lock:
            return tuple(self._snapshots)

    @property
    def summary(self) -> ResourceSamplingSummary:
        if self._process_sampling_failed:
            raise ResourceSamplingError("process resource sampling failed") from None
        snapshots = self.snapshots
        available_vram = [item.vram_bytes for item in snapshots if item.vram_bytes is not None]
        return ResourceSamplingSummary(
            sample_count=len(snapshots),
            peak_rss_bytes=max((item.rss_bytes for item in snapshots), default=0),
            peak_vram_bytes=(
                max(available_vram) if available_vram and self._vram_unavailable is None else None
            ),
            vram_unavailable=self._vram_unavailable,
        )

    @property
    def is_running(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    @property
    def worker_is_daemon(self) -> bool:
        return self._worker is not None and self._worker.daemon

    def _process_tree(self) -> tuple[ProcessHandle, ...]:
        root = self._process_collector(self._pid)
        processes = (root, *root.children(recursive=True))
        by_pid: dict[int, ProcessHandle] = {}
        for process in processes:
            process_pid = process.pid
            if (
                isinstance(process_pid, bool)
                or not isinstance(process_pid, int)
                or process_pid <= 0
            ):
                raise ValueError("process collector returned an invalid pid")
            by_pid[process_pid] = process
        return tuple(by_pid.values())

    def snapshot(self) -> ResourceSnapshot:
        try:
            return self._snapshot()
        except Exception:
            self._process_sampling_failed = True
            raise

    def _snapshot(self) -> ResourceSnapshot:
        monotonic_ns = self._clock_ns()
        if isinstance(monotonic_ns, bool) or not isinstance(monotonic_ns, int) or monotonic_ns < 0:
            raise ValueError("clock_ns must return a non-negative integer")
        processes = self._process_tree()
        rss_bytes = 0
        for process in processes:
            rss = process.memory_info().rss
            if isinstance(rss, bool) or not isinstance(rss, int) or rss < 0:
                raise ValueError("process collector returned an invalid RSS byte count")
            rss_bytes += rss

        vram_bytes: int | None = None
        if self._vram_collector is not None:
            try:
                vram_bytes = self._vram_collector(tuple(process.pid for process in processes))
                if (
                    isinstance(vram_bytes, bool)
                    or not isinstance(vram_bytes, int)
                    or vram_bytes < 0
                ):
                    raise ValueError("VRAM collector returned an invalid byte count")
            except Exception:
                self._close_vram_collector()
                self._vram_unavailable = MetricUnavailable(
                    code="collector_sampling_failed",
                    optional_extra=_NVML_OPTIONAL_EXTRA,
                )
                vram_bytes = None

        snapshot = ResourceSnapshot(
            monotonic_ns=monotonic_ns,
            rss_bytes=rss_bytes,
            vram_bytes=vram_bytes,
            vram_unavailable=self._vram_unavailable,
        )
        with self._lock:
            self._snapshots.append(snapshot)
        return snapshot

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval_seconds):
            try:
                self.snapshot()
            except Exception:
                return

    def __enter__(self) -> ResourceSampler:
        if self._worker is not None:
            raise RuntimeError("ResourceSampler instances cannot be reused")
        self._stop_event.clear()
        try:
            self.snapshot()
            self._worker = threading.Thread(
                target=self._run,
                name=f"resource-sampler-{self._pid}",
                daemon=True,
            )
            self._worker.start()
        except Exception:
            self._stop_event.set()
            self._close_vram_collector()
            raise
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self._stop_event.set()
        if self._worker is not None:
            self._worker.join()
        self._close_vram_collector()
        if exc_type is None and self._process_sampling_failed:
            raise ResourceSamplingError("process resource sampling failed") from None

    def _close_vram_collector(self) -> None:
        collector = self._vram_collector
        self._vram_collector = None
        if collector is not None:
            try:
                collector.close()
            except Exception:
                self._vram_unavailable = MetricUnavailable(
                    code="collector_shutdown_failed",
                    optional_extra=_NVML_OPTIONAL_EXTRA,
                )


def calculate_rtf(wall_seconds: float, audio_seconds: float) -> float:
    """Return real-time factor while rejecting missing or fabricated durations."""

    wall = _require_positive_float(wall_seconds, "wall_seconds")
    audio = _require_positive_float(audio_seconds, "audio_seconds")
    return wall / audio


def _percentile_type7(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    fraction = position - lower_index
    return ordered[lower_index] + (ordered[upper_index] - ordered[lower_index]) * fraction


def _percentiles(values: Sequence[float]) -> PercentileSummary:
    if not values:
        return PercentileSummary(p50=None, p90=None, maximum=None)
    return PercentileSummary(
        p50=_percentile_type7(values, 0.5),
        p90=_percentile_type7(values, 0.9),
        maximum=max(values),
    )


def summarize_performance(
    observations: Sequence[PerformanceObservation],
) -> PerformanceSummary:
    """Collapse three repetitions per successful meeting into aggregate metrics."""

    grouped: dict[str, list[PerformanceObservation]] = defaultdict(list)
    for observation in observations:
        if not isinstance(observation, PerformanceObservation):
            raise ValueError("observations must contain PerformanceObservation values")
        grouped[observation.meeting_id].append(observation)

    excluded_ids: list[str] = []
    per_meeting_rtf: list[float] = []
    durations: list[float] = []
    median_model: list[float] = []
    median_stt: list[float] = []
    median_job: list[float] = []
    for meeting_id, meeting_observations in grouped.items():
        repetitions = [item.repetition for item in meeting_observations]
        if len(repetitions) != len(set(repetitions)):
            raise ValueError(f"meeting {meeting_id!r} has duplicate repetitions")
        if len(meeting_observations) != 3:
            raise ValueError(f"meeting {meeting_id!r} must have exactly three repetitions")
        if set(repetitions) != {0, 1, 2}:
            raise ValueError(f"meeting {meeting_id!r} repetitions must be {{0, 1, 2}}")
        if any(not item.succeeded for item in meeting_observations):
            excluded_ids.append(meeting_id)
            continue

        audio_values = {item.audio_seconds for item in meeting_observations}
        if len(audio_values) != 1:
            raise ValueError(f"meeting {meeting_id!r} must use one audio duration")
        duration = next(iter(audio_values))
        assert duration is not None
        model = statistics.median(
            item.model_call_seconds
            for item in meeting_observations
            if item.model_call_seconds is not None
        )
        stt = statistics.median(
            item.stt_wall_seconds
            for item in meeting_observations
            if item.stt_wall_seconds is not None
        )
        job = statistics.median(
            item.job_e2e_seconds
            for item in meeting_observations
            if item.job_e2e_seconds is not None
        )
        durations.append(duration)
        median_model.append(model)
        median_stt.append(stt)
        median_job.append(job)
        per_meeting_rtf.append(calculate_rtf(stt, duration))

    corpus_rtf = sum(median_stt) / sum(durations) if durations else None
    excluded = tuple(sorted(excluded_ids))
    included_count = len(grouped) - len(excluded)
    return PerformanceSummary(
        meeting_count=len(grouped),
        included_meeting_count=included_count,
        excluded_meeting_count=len(excluded),
        excluded_meeting_ids=excluded,
        corpus_rtf=corpus_rtf,
        per_meeting_rtf=_percentiles(per_meeting_rtf),
        model_call_seconds=_percentiles(median_model),
        stt_wall_seconds=_percentiles(median_stt),
        job_e2e_seconds=_percentiles(median_job),
    )


def compare_prediction_hashes(runs: Sequence[PredictionDigest]) -> DeterminismReport:
    """Compare canonical prediction digests against the lowest repetition."""

    if not runs:
        raise ValueError("runs must contain at least one prediction digest")
    if any(not isinstance(run, PredictionDigest) for run in runs):
        raise ValueError("runs must contain PredictionDigest values")
    ordered = sorted(runs, key=lambda item: item.repetition)
    if len({run.repetition for run in ordered}) != len(ordered):
        raise ValueError("prediction digest repetitions must be unique")
    baseline = ordered[0]
    mismatches = tuple(
        run.repetition for run in ordered[1:] if run.canonical_hash != baseline.canonical_hash
    )
    return DeterminismReport(
        deterministic=not mismatches,
        canonical_hash=baseline.canonical_hash,
        mismatched_repetitions=mismatches,
        run_count=len(ordered),
    )
