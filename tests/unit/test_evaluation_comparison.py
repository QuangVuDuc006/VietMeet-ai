import json
from pathlib import Path

import pytest

from vietmeet.evaluation.comparison import (
    ComparisonError,
    compare_stt_runs,
    write_comparison_artifacts,
)


def _write_run(
    root: Path,
    name: str,
    *,
    role: str,
    metrics: dict[str, object] | None = None,
    invalid_ids: set[str] | None = None,
) -> Path:
    run = root / name
    run.mkdir()
    samples = [
        {
            "sample_id": sample_id,
            "audio_path": f"audio/{sample_id}.wav",
            "reference_text": f"reference {sample_id}",
            "category": "clean",
            "duration_seconds": 2.0,
            "speaker_count": 1,
            "accent": "north",
            "noise_level": "clean",
            "domain": "meeting",
            "contains_technical_terms": False,
            "notes": "reviewed",
            "timestamp_validation": {
                "is_valid": sample_id not in (invalid_ids or set()),
                "errors": [],
            },
        }
        for sample_id in ("a", "b")
    ]
    aggregate = {
        "normalized_wer": 0.20,
        "normalized_cer": 0.10,
        "semantic_normalized_wer": 0.20,
        "semantic_normalized_cer": 0.10,
        "real_time_factor": 0.10,
        "failed_sample_count": 0,
        "invalid_timestamp_sample_count": len(invalid_ids or set()),
    }
    aggregate.update(metrics or {})
    config: dict[str, object] = {
        "run_id": name,
        "dataset": {
            "version": "v1",
            "manifest_name": "manifest_vivos_100_seed42.jsonl",
            "sample_count": len(samples),
            "categories": ["clean"],
        },
        "model": {
            "model_size": "base",
            "device": "cuda",
            "compute_type": "float16",
            "runtime_device": "cuda",
            "runtime_compute_type": "float16",
            "language": "vi",
            "beam_size": 5,
        },
        "timestamp_validation": {
            "duration_tolerance_seconds": 0.5,
            "overlap_warning_seconds": 0.1,
            "fail_on_invalid_timestamps": False,
            "timestamps_are_modified": role != "baseline",
        },
        "inference_parameters": {
            "vad_filter": role == "vad",
            "word_timestamps": False,
        },
    }
    if role != "baseline":
        config["enhanced_mode"] = {
            "vad": {
                "enabled": role == "vad",
                "threshold": 0.5,
                "min_speech_duration_ms": 0,
                "min_silence_duration_ms": 2000,
                "speech_pad_ms": 400,
            },
            "chunking": {"enabled": True, "max_chunk_seconds": 300, "overlap_seconds": 5},
        }
    (run / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (run / "summary.json").write_text(
        json.dumps({"aggregate_metrics": aggregate}), encoding="utf-8"
    )
    (run / "samples.jsonl").write_text(
        "\n".join(json.dumps(sample) for sample in samples) + "\n", encoding="utf-8"
    )
    return run


def _replace_config_value(run: Path, *path: str, value: object) -> None:
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    target = config
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    (run / "config.json").write_text(json.dumps(config), encoding="utf-8")


def _delete_config_value(run: Path, *path: str) -> None:
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    target = config
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    (run / "config.json").write_text(json.dumps(config), encoding="utf-8")


def _runs(tmp_path: Path) -> tuple[Path, Path, Path]:
    return (
        _write_run(tmp_path, "baseline", role="baseline"),
        _write_run(tmp_path, "no-vad", role="no_vad"),
        _write_run(tmp_path, "vad", role="vad"),
    )


def test_comparison_accepts_compatible_passing_candidates_and_reports_deltas(
    tmp_path: Path,
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    summary = json.loads((no_vad / "summary.json").read_text(encoding="utf-8"))
    summary["aggregate_metrics"]["normalized_wer"] = 0.21
    (no_vad / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    comparison = compare_stt_runs(baseline, no_vad, vad)

    assert comparison["compatible"] is True
    assert comparison["passed"] is True
    assert comparison["candidates"]["chunked_no_vad"]["deltas"]["normalized_wer"] == pytest.approx(
        0.01
    )


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("model", "device"), "cpu"),
        (("model", "compute_type"), "int8"),
        (("model", "runtime_device"), "cpu"),
        (("dataset", "sample_count"), 3),
        (("dataset", "categories"), ["other"]),
        (("timestamp_validation", "duration_tolerance_seconds"), 0.25),
    ],
)
def test_comparison_rejects_each_configuration_compatibility_change(
    tmp_path: Path,
    path: tuple[str, str],
    value: object,
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    _replace_config_value(no_vad, *path, value=value)

    with pytest.raises(ComparisonError, match="incompatible"):
        compare_stt_runs(baseline, no_vad, vad)


@pytest.mark.parametrize(
    ("role", "path", "value"),
    [
        ("baseline", ("enhanced_mode",), {"unexpected": True}),
        ("no_vad", ("enhanced_mode", "vad", "enabled"), True),
        ("vad", ("enhanced_mode", "vad", "enabled"), False),
        ("no_vad", ("enhanced_mode", "chunking", "max_chunk_seconds"), 299),
        ("vad", ("enhanced_mode", "vad", "threshold"), 0.6),
    ],
)
def test_comparison_rejects_mislabeled_or_nonprovisional_modes(
    tmp_path: Path,
    role: str,
    path: tuple[str, ...],
    value: object,
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    run = {"baseline": baseline, "no_vad": no_vad, "vad": vad}[role]
    _replace_config_value(run, *path, value=value)

    with pytest.raises(ComparisonError, match="incompatible"):
        compare_stt_runs(baseline, no_vad, vad)


@pytest.mark.parametrize(
    ("role", "path", "value"),
    [
        # The first mutation is the reported regression: a baseline masquerading
        # as unenhanced while its VAD inference flag is enabled.
        ("baseline", ("inference_parameters", "vad_filter"), True),
        ("baseline", ("inference_parameters", "word_timestamps"), True),
        ("baseline", ("timestamp_validation", "timestamps_are_modified"), True),
        ("no_vad", ("inference_parameters", "vad_filter"), True),
        ("no_vad", ("inference_parameters", "word_timestamps"), True),
        ("no_vad", ("timestamp_validation", "timestamps_are_modified"), False),
        ("vad", ("inference_parameters", "vad_filter"), False),
        ("vad", ("inference_parameters", "word_timestamps"), True),
        ("vad", ("timestamp_validation", "timestamps_are_modified"), False),
        ("baseline", ("inference_parameters", "vad_filter"), "false"),
        ("no_vad", ("inference_parameters", "vad_filter"), 0),
        ("vad", ("timestamp_validation", "timestamps_are_modified"), None),
    ],
)
def test_comparison_rejects_role_flag_mutations(
    tmp_path: Path,
    role: str,
    path: tuple[str, str],
    value: object,
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    run = {"baseline": baseline, "no_vad": no_vad, "vad": vad}[role]
    _replace_config_value(run, *path, value=value)

    with pytest.raises(ComparisonError, match="incompatible"):
        compare_stt_runs(baseline, no_vad, vad)


@pytest.mark.parametrize(
    ("role", "path"),
    [
        ("baseline", ("inference_parameters", "vad_filter")),
        ("baseline", ("inference_parameters", "word_timestamps")),
        ("baseline", ("timestamp_validation", "timestamps_are_modified")),
        ("no_vad", ("inference_parameters", "vad_filter")),
        ("no_vad", ("inference_parameters", "word_timestamps")),
        ("no_vad", ("timestamp_validation", "timestamps_are_modified")),
        ("vad", ("inference_parameters", "vad_filter")),
        ("vad", ("inference_parameters", "word_timestamps")),
        ("vad", ("timestamp_validation", "timestamps_are_modified")),
    ],
)
def test_comparison_rejects_missing_role_flags(
    tmp_path: Path,
    role: str,
    path: tuple[str, str],
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    run = {"baseline": baseline, "no_vad": no_vad, "vad": vad}[role]
    _delete_config_value(run, *path)

    with pytest.raises(ComparisonError, match="incompatible"):
        compare_stt_runs(baseline, no_vad, vad)


def test_comparison_rejects_sample_content_changes_and_same_runs(tmp_path: Path) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    samples_path = no_vad / "samples.jsonl"
    samples = [json.loads(line) for line in samples_path.read_text(encoding="utf-8").splitlines()]
    samples[0]["reference_text"] = "different reviewed transcript"
    samples_path.write_text(
        "\n".join(json.dumps(sample) for sample in samples) + "\n", encoding="utf-8"
    )

    with pytest.raises(ComparisonError, match="incompatible"):
        compare_stt_runs(baseline, no_vad, vad)
    with pytest.raises(ComparisonError, match="distinct"):
        compare_stt_runs(baseline, baseline, vad)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("normalized_wer", "NaN"),
        ("real_time_factor", "Infinity"),
        ("normalized_cer", True),
        ("semantic_normalized_cer", -0.1),
        ("failed_sample_count", -1),
        ("failed_sample_count", 0.5),
    ],
)
def test_comparison_rejects_nonfinite_or_invalid_metrics(
    tmp_path: Path,
    key: str,
    value: object,
) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    summary_path = no_vad / "summary.json"
    if isinstance(value, str):
        summary_path.write_text(
            '{"aggregate_metrics":{"normalized_wer":' + value + "}}", encoding="utf-8"
        )
    else:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["aggregate_metrics"][key] = value
        summary_path.write_text(json.dumps(summary), encoding="utf-8")

    with pytest.raises(ComparisonError, match="invalid completed run"):
        compare_stt_runs(baseline, no_vad, vad)


def test_comparison_lists_exact_failed_gates_and_new_invalid_timestamp_ids(tmp_path: Path) -> None:
    baseline = _write_run(tmp_path, "baseline", role="baseline", invalid_ids={"a"})
    no_vad = _write_run(
        tmp_path,
        "no-vad",
        role="no_vad",
        metrics={"normalized_cer": 0.11, "failed_sample_count": 1},
        invalid_ids={"a", "b"},
    )
    vad = _write_run(tmp_path, "vad", role="vad")

    comparison = compare_stt_runs(baseline, no_vad, vad)

    candidate = comparison["candidates"]["chunked_no_vad"]
    assert comparison["passed"] is False
    assert candidate["new_invalid_timestamp_sample_ids"] == ["b"]
    assert {gate["gate"] for gate in candidate["failing_gates"]} == {
        "normalized_cer",
        "failures",
        "new_invalid_timestamp_sample_ids",
    }


def test_comparison_artifacts_are_exclusive_and_deterministic(tmp_path: Path) -> None:
    baseline, no_vad, vad = _runs(tmp_path)
    comparison = compare_stt_runs(baseline, no_vad, vad)
    first_output = tmp_path / "comparison-one"
    second_output = tmp_path / "comparison-two"

    write_comparison_artifacts(comparison, first_output)
    write_comparison_artifacts(comparison, second_output)

    assert (first_output / "comparison.json").read_text(encoding="utf-8") == (
        second_output / "comparison.json"
    ).read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_comparison_artifacts(comparison, first_output)
