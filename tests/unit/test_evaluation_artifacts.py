import copy
import json
from pathlib import Path

from vietmeet.evaluation.artifacts import build_report, write_run_artifacts


def _config() -> dict[str, object]:
    return {
        "run_id": "test-run",
        "timestamp_utc": "2026-07-19T00:00:00Z",
        "environment": {
            "git_commit": None,
            "application_version": "0.1.0",
            "python_version": "3.11.15",
            "package_versions": {"faster-whisper": "1.2.1", "jiwer": "4.0.0"},
            "hardware": {
                "operating_system": "Windows",
                "os_release": "test",
                "machine": "AMD64",
                "logical_cpu_count": 1,
                "cuda_device_count": 1,
            },
        },
        "dataset": {
            "version": "test-v1",
            "manifest_name": "manifest.jsonl",
            "categories": ["public_clean_read_speech"],
        },
        "model": {
            "model_size": "small",
            "device": "cuda",
            "compute_type": "float16",
            "language": "vi",
            "beam_size": 5,
        },
    }


def _metrics() -> dict[str, object]:
    return {
        "sample_count": 11,
        "successful_sample_count": 11,
        "failed_sample_count": 0,
        "invalid_timestamp_sample_count": 0,
        "strict_wer": 0.4,
        "strict_cer": 0.3,
        "normalized_wer": 0.3,
        "normalized_cer": 0.2,
        "semantic_normalized_wer": 0.2,
        "semantic_normalized_cer": 0.1,
        "total_audio_duration_seconds": 11.0,
        "total_inference_duration_seconds": 1.1,
        "mean_sample_latency_seconds": 0.1,
        "median_sample_latency_seconds": 0.1,
        "real_time_factor": 0.1,
    }


def _summary() -> dict[str, object]:
    aggregate = _metrics()
    return {
        "run_id": "test-run",
        "sample_count": 11,
        "aggregate_metrics": aggregate,
        "category_metrics": {"public_clean_read_speech": copy.deepcopy(aggregate)},
    }


def _sample(
    sample_id: str,
    normalized_cer: float,
    semantic_normalized_cer: float,
    *,
    reference_text: str = "reference",
    hypothesis_text: str = "hypothesis",
) -> dict[str, object]:
    return {
        "sample_id": sample_id,
        "category": "public_clean_read_speech",
        "audio_path": f"audio/{sample_id}.wav",
        "reference_text": reference_text,
        "hypothesis_text": hypothesis_text,
        "status": "success",
        "strict_cer": normalized_cer,
        "normalized_cer": normalized_cer,
        "semantic_normalized_cer": semantic_normalized_cer,
        "timestamp_validation": {"is_valid": True, "errors": [], "warnings": []},
    }


def _sample_ids(section: str) -> list[str]:
    return [
        line.split("|")[1].strip()
        for line in section.splitlines()
        if line.startswith("| ") and not line.startswith(("| Sample", "| ---"))
    ]


def test_report_ranks_normalized_and_semantic_worst_samples_independently(
    tmp_path: Path,
) -> None:
    samples = [
        _sample(
            "number-equivalent",
            0.99,
            0.0,
            reference_text="chín mươi sáu",
            hypothesis_text="96",
        ),
        _sample("alpha", 0.90, 0.10),
        _sample("beta", 0.80, 0.90),
        _sample("gamma", 0.79, 0.80),
        _sample("delta", 0.78, 0.70),
        _sample("epsilon", 0.77, 0.60),
        _sample("tie-high", 0.76, 0.50),
        _sample("tie-low", 0.75, 0.50),
        _sample("eta", 0.74, 0.40),
        _sample("theta", 0.73, 0.30),
        _sample("iota", 0.72, 0.20),
    ]
    summary = _summary()
    original_summary = copy.deepcopy(summary)
    run_directory = tmp_path / "run"

    write_run_artifacts(
        run_directory,
        config=_config(),
        summary=summary,
        samples=samples,
    )

    report = (run_directory / "report.md").read_text(encoding="utf-8")
    normalized_heading = "## Worst-performing samples\n"
    semantic_heading = "## Worst-performing samples by semantic-normalized CER\n"
    normalized_section = report.split(normalized_heading, maxsplit=1)[1].split(
        semantic_heading, maxsplit=1
    )[0]
    semantic_section = report.split(semantic_heading, maxsplit=1)[1].split(
        "## Timestamp failures", maxsplit=1
    )[0]

    assert _sample_ids(normalized_section) == [
        "number-equivalent",
        "alpha",
        "beta",
        "gamma",
        "delta",
        "epsilon",
        "tie-high",
        "tie-low",
        "eta",
        "theta",
    ]
    assert _sample_ids(semantic_section) == [
        "beta",
        "gamma",
        "delta",
        "epsilon",
        "tie-high",
        "tie-low",
        "eta",
        "theta",
        "iota",
        "alpha",
    ]
    assert "Ranked by semantic-normalized CER, then normalized CER." in semantic_section
    assert "| Sample | Category | Normalized CER | Semantic-normalized CER |" in semantic_section
    assert "number-equivalent" not in semantic_section
    assert summary == original_summary
    assert json.loads((run_directory / "summary.json").read_text(encoding="utf-8")) == summary

    normalized_worst_samples = samples[:10]
    expected_worst_payload = [
        {
            "sample_id": sample["sample_id"],
            "category": sample["category"],
            "reference_text": sample["reference_text"],
            "hypothesis_text": sample["hypothesis_text"],
            "strict_cer": sample["strict_cer"],
            "normalized_cer": sample["normalized_cer"],
        }
        for sample in normalized_worst_samples
    ]
    expected_worst_json = (
        json.dumps(
            expected_worst_payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    )
    assert (run_directory / "errors" / "worst_cer.json").read_text(
        encoding="utf-8"
    ) == expected_worst_json
    assert {
        path.relative_to(run_directory).as_posix()
        for path in run_directory.rglob("*")
        if path.is_file()
    } == {
        "config.json",
        "summary.json",
        "samples.jsonl",
        "report.md",
        "errors/worst_cer.json",
        "errors/timestamp_failures.json",
        "errors/failed_samples.json",
    }


def test_build_report_keeps_existing_positional_call_compatible() -> None:
    report = build_report(_config(), _summary(), [], [], [])

    assert "## Worst-performing samples" in report
    assert "## Worst-performing samples by semantic-normalized CER" in report
