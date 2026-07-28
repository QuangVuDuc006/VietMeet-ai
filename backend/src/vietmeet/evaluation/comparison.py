"""Deterministic compatibility and gate checks for completed STT evaluation runs."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vietmeet.evaluation.artifacts import atomic_write_text


class ComparisonError(ValueError):
    """A requested run comparison cannot be evaluated safely."""


_GATES: tuple[tuple[str, str, float], ...] = (
    ("normalized_wer", "normalized_wer", 0.2225),
    ("normalized_cer", "normalized_cer", 0.1092),
    ("semantic_normalized_wer", "semantic_normalized_wer", 0.2163),
    ("semantic_normalized_cer", "semantic_normalized_cer", 0.1051),
    ("real_time_factor", "real_time_factor", 0.1044),
    ("failures", "failed_sample_count", 0.0),
)
_DATASET_KEYS = ("version", "manifest_name", "sample_count", "categories")
_MODEL_KEYS = ("model_size", "device", "compute_type", "language", "beam_size")
_TIMESTAMP_KEYS = (
    "duration_tolerance_seconds",
    "overlap_warning_seconds",
    "fail_on_invalid_timestamps",
)
_SAMPLE_IDENTITY_KEYS = (
    "sample_id",
    "audio_path",
    "reference_text",
    "category",
    "duration_seconds",
    "speaker_count",
    "accent",
    "noise_level",
    "domain",
    "contains_technical_terms",
    "notes",
)
_DEFAULT_VAD = {
    "enabled": True,
    "threshold": 0.5,
    "min_speech_duration_ms": 0,
    "min_silence_duration_ms": 2000,
    "speech_pad_ms": 400,
}
_PROVISIONAL_CHUNK = {"enabled": True, "max_chunk_seconds": 300, "overlap_seconds": 5}


def _reject_nonfinite_constant(value: str) -> object:
    raise ValueError(f"unsupported JSON constant: {value}")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        decoded = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_nonfinite_constant,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ComparisonError(f"invalid completed run artifact: {path}") from exc
    if not isinstance(decoded, dict):
        raise ComparisonError(f"invalid completed run artifact: {path}")
    return decoded


def _read_run(run_directory: Path) -> dict[str, Any]:
    if not run_directory.is_dir():
        raise ComparisonError(f"invalid completed run directory: {run_directory}")
    config = _read_json(run_directory / "config.json")
    summary = _read_json(run_directory / "summary.json")
    try:
        samples = [
            json.loads(line, parse_constant=_reject_nonfinite_constant)
            for line in (run_directory / "samples.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ComparisonError(
            f"invalid completed run artifact: {run_directory / 'samples.jsonl'}"
        ) from exc
    if not all(isinstance(sample, dict) for sample in samples):
        raise ComparisonError(f"invalid completed run artifact: {run_directory / 'samples.jsonl'}")
    return {
        "directory": str(run_directory.resolve()),
        "config": config,
        "summary": summary,
        "samples": samples,
    }


def _mapping(value: object, context: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ComparisonError(f"invalid completed run {context}")
    return value


def _sample_ids(run: Mapping[str, Any]) -> list[str]:
    identifiers: list[str] = []
    for sample in run["samples"]:
        if not isinstance(sample.get("sample_id"), str):
            raise ComparisonError("invalid completed run sample_id")
        identifiers.append(sample["sample_id"])
    if len(identifiers) != len(set(identifiers)):
        raise ComparisonError("invalid completed run duplicate sample_id")
    return sorted(identifiers)


def _sample_identity(run: Mapping[str, Any]) -> dict[str, tuple[object, ...]]:
    identities: dict[str, tuple[object, ...]] = {}
    for sample in run["samples"]:
        if any(key not in sample for key in _SAMPLE_IDENTITY_KEYS):
            raise ComparisonError("invalid completed run sample identity")
        sample_id = sample["sample_id"]
        if not isinstance(sample_id, str):
            raise ComparisonError("invalid completed run sample identity")
        identities[sample_id] = tuple(sample[key] for key in _SAMPLE_IDENTITY_KEYS)
    return identities


def _invalid_timestamp_ids(run: Mapping[str, Any]) -> list[str]:
    invalid: list[str] = []
    for sample in run["samples"]:
        validation = sample.get("timestamp_validation")
        if isinstance(validation, Mapping) and validation.get("is_valid") is False:
            sample_id = sample.get("sample_id")
            if isinstance(sample_id, str):
                invalid.append(sample_id)
    return sorted(invalid)


def _ensure_compatible(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    issues: list[str] = []
    baseline_config = _mapping(baseline["config"], "config")
    candidate_config = _mapping(candidate["config"], "config")
    baseline_dataset = _mapping(baseline_config.get("dataset"), "dataset")
    candidate_dataset = _mapping(candidate_config.get("dataset"), "dataset")
    baseline_model = _mapping(baseline_config.get("model"), "model")
    candidate_model = _mapping(candidate_config.get("model"), "model")
    baseline_timestamps = _mapping(baseline_config.get("timestamp_validation"), "timestamps")
    candidate_timestamps = _mapping(candidate_config.get("timestamp_validation"), "timestamps")
    for key in _DATASET_KEYS:
        if baseline_dataset.get(key) != candidate_dataset.get(key):
            issues.append(f"dataset.{key}")
    for key in _MODEL_KEYS:
        if baseline_model.get(key) != candidate_model.get(key):
            issues.append(f"model.{key}")
    for key in _TIMESTAMP_KEYS:
        if baseline_timestamps.get(key) != candidate_timestamps.get(key):
            issues.append(f"timestamp_validation.{key}")
    for key in ("runtime_device", "runtime_compute_type"):
        baseline_runtime = baseline_model.get(key)
        candidate_runtime = candidate_model.get(key)
        if (
            baseline_runtime is not None
            and candidate_runtime is not None
            and baseline_runtime != candidate_runtime
        ):
            issues.append(f"model.{key}")
    baseline_identity = _sample_identity(baseline)
    candidate_identity = _sample_identity(candidate)
    if baseline_identity != candidate_identity:
        issues.append("sample_identity")
    return issues


def _number(metrics: Mapping[str, Any], key: str) -> float:
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ComparisonError(f"invalid completed run aggregate_metrics.{key}")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise ComparisonError(f"invalid completed run aggregate_metrics.{key}")
    return parsed


def _count(metrics: Mapping[str, Any], key: str) -> int:
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ComparisonError(f"invalid completed run aggregate_metrics.{key}")
    return value


def _validated_metrics(run: Mapping[str, Any]) -> Mapping[str, Any]:
    summary = _mapping(run["summary"], "summary")
    metrics = _mapping(summary.get("aggregate_metrics"), "aggregate_metrics")
    for _, key, _ in _GATES:
        if key == "failed_sample_count":
            _count(metrics, key)
        else:
            _number(metrics, key)
    _count(metrics, "invalid_timestamp_sample_count")
    return metrics


def _mode_issues(run: Mapping[str, Any], expected_role: str) -> list[str]:
    config = _mapping(run["config"], "config")
    issues: list[str] = []
    inference_parameters = config.get("inference_parameters")
    timestamp_validation = config.get("timestamp_validation")
    expected_vad_filter = expected_role == "chunked_vad"
    expected_timestamps_modified = expected_role != "baseline"
    if not isinstance(inference_parameters, Mapping):
        issues.append(f"{expected_role}.inference_parameters")
    else:
        for key, expected_value in (
            ("vad_filter", expected_vad_filter),
            ("word_timestamps", False),
        ):
            if inference_parameters.get(key) is not expected_value:
                issues.append(f"{expected_role}.inference_parameters.{key}")
    if not isinstance(timestamp_validation, Mapping):
        issues.append(f"{expected_role}.timestamp_validation")
    elif timestamp_validation.get("timestamps_are_modified") is not expected_timestamps_modified:
        issues.append(f"{expected_role}.timestamp_validation.timestamps_are_modified")

    enhanced = config.get("enhanced_mode")
    if expected_role == "baseline":
        return issues if "enhanced_mode" not in config else issues + ["baseline.enhanced_mode"]
    if not isinstance(enhanced, Mapping):
        return issues + [f"{expected_role}.enhanced_mode"]
    vad = enhanced.get("vad")
    chunking = enhanced.get("chunking")
    if not isinstance(vad, Mapping) or not isinstance(chunking, Mapping):
        return issues + [f"{expected_role}.enhanced_mode"]
    expected_vad = dict(_DEFAULT_VAD)
    expected_vad["enabled"] = expected_vad_filter
    if dict(vad) != expected_vad:
        issues.append(f"{expected_role}.vad")
    if dict(chunking) != _PROVISIONAL_CHUNK:
        issues.append(f"{expected_role}.chunking")
    return issues


def _candidate_result(
    baseline: Mapping[str, Any], candidate: Mapping[str, Any]
) -> dict[str, object]:
    baseline_metrics = _validated_metrics(baseline)
    candidate_metrics = _validated_metrics(candidate)
    deltas = {
        key: (
            _count(candidate_metrics, key) - _count(baseline_metrics, key)
            if key == "failed_sample_count"
            else _number(candidate_metrics, key) - _number(baseline_metrics, key)
        )
        for _, key, _ in _GATES
    }
    new_invalid_ids = sorted(
        set(_invalid_timestamp_ids(candidate)) - set(_invalid_timestamp_ids(baseline))
    )
    failing_gates = [
        {
            "gate": gate,
            "actual": (
                _count(candidate_metrics, key)
                if key == "failed_sample_count"
                else _number(candidate_metrics, key)
            ),
            "maximum": maximum,
        }
        for gate, key, maximum in _GATES
        if (
            _count(candidate_metrics, key)
            if key == "failed_sample_count"
            else _number(candidate_metrics, key)
        )
        > maximum
    ]
    if new_invalid_ids:
        failing_gates.append(
            {
                "gate": "new_invalid_timestamp_sample_ids",
                "actual": new_invalid_ids,
                "maximum": [],
            }
        )
    return {
        "run_directory": candidate["directory"],
        "passed": not failing_gates,
        "deltas": deltas,
        "new_invalid_timestamp_sample_ids": new_invalid_ids,
        "failing_gates": failing_gates,
    }


def compare_stt_runs(
    baseline_directory: Path,
    chunked_no_vad_directory: Path,
    chunked_vad_directory: Path,
) -> dict[str, object]:
    """Compare three completed runs and independently gate both chunked candidates."""

    baseline = _read_run(baseline_directory)
    no_vad = _read_run(chunked_no_vad_directory)
    vad = _read_run(chunked_vad_directory)
    runs = (baseline, no_vad, vad)
    directories = [run["directory"] for run in runs]
    run_ids = [_mapping(run["config"], "config").get("run_id") for run in runs]
    if len(set(directories)) != len(directories) or len(set(run_ids)) != len(run_ids):
        raise ComparisonError(
            "incompatible completed STT runs: distinct run directories and IDs required"
        )
    for run in runs:
        _validated_metrics(run)
    mode_issues = {
        "baseline": _mode_issues(baseline, "baseline"),
        "chunked_no_vad": _mode_issues(no_vad, "chunked_no_vad"),
        "chunked_vad": _mode_issues(vad, "chunked_vad"),
    }
    incompatible = {name: issues for name, issues in mode_issues.items() if issues}
    if incompatible:
        details = "; ".join(
            f"{name}: {', '.join(issues)}" for name, issues in sorted(incompatible.items())
        )
        raise ComparisonError(f"incompatible completed STT runs: {details}")
    incompatibilities = {
        "chunked_no_vad": _ensure_compatible(baseline, no_vad),
        "chunked_vad": _ensure_compatible(baseline, vad),
    }
    incompatible = {name: issues for name, issues in incompatibilities.items() if issues}
    if incompatible:
        details = "; ".join(
            f"{name}: {', '.join(issues)}" for name, issues in sorted(incompatible.items())
        )
        raise ComparisonError(f"incompatible completed STT runs: {details}")
    candidates = {
        "chunked_no_vad": _candidate_result(baseline, no_vad),
        "chunked_vad": _candidate_result(baseline, vad),
    }
    return {
        "comparison_schema_version": 1,
        "compatible": True,
        "passed": all(bool(candidate["passed"]) for candidate in candidates.values()),
        "gates": {gate: maximum for gate, _, maximum in _GATES}
        | {"new_invalid_timestamp_sample_ids": []},
        "baseline_run_directory": baseline["directory"],
        "candidates": candidates,
    }


def _markdown(comparison: Mapping[str, object]) -> str:
    lines = [
        "# STT Evaluation Comparison",
        "",
        (
            "The max-300-second / overlap-5-second settings are provisional benchmark candidates, "
            "not production defaults."
        ),
        "",
        f"Overall decision: **{'PASS' if comparison['passed'] else 'FAIL'}**",
        "",
        "## Gates",
        "",
        "| Gate | Maximum |",
        "| --- | ---: |",
    ]
    gates = _mapping(comparison["gates"], "gates")
    for key, value in gates.items():
        lines.append(f"| {key} | {value} |")
    for name, candidate_value in _mapping(comparison["candidates"], "candidates").items():
        candidate = _mapping(candidate_value, "candidate")
        decision = "PASS" if candidate["passed"] else "FAIL"
        lines.extend(["", f"## {name}", "", f"Decision: **{decision}**", ""])
        lines.extend(["| Metric delta vs baseline | Delta |", "| --- | ---: |"])
        for metric, delta in _mapping(candidate["deltas"], "deltas").items():
            lines.append(f"| {metric} | {float(delta):+.6f} |")
        failures = candidate["failing_gates"]
        if failures:
            lines.extend(["", "Failing gates:"])
            for failure in failures:
                assert isinstance(failure, Mapping)
                description = (
                    f"- `{failure['gate']}`: actual `{failure['actual']}`, "
                    f"maximum `{failure['maximum']}`"
                )
                lines.append(description)
        else:
            lines.extend(["", "No failing gates."])
    return "\n".join(lines) + "\n"


def write_comparison_artifacts(comparison: Mapping[str, object], output_directory: Path) -> None:
    """Write deterministic comparison files only to the caller-selected output directory."""

    output_directory.mkdir(parents=True, exist_ok=False)
    atomic_write_text(
        output_directory / "comparison.json",
        json.dumps(comparison, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        + "\n",
    )
    atomic_write_text(output_directory / "comparison.md", _markdown(comparison))
