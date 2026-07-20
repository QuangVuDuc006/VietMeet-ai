import json
import os
from pathlib import Path
from uuid import uuid4

_WORST_SAMPLE_LIMIT = 10


def _json_text(value: object, *, indent: int | None = 2) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        indent=indent,
        sort_keys=True,
        allow_nan=False,
    )


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _cell(value: object) -> str:
    if value is None:
        return "n/a"
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _rate(value: object) -> str:
    return "n/a" if value is None else f"{float(value):.4f}"


def _seconds(value: object) -> str:
    return "n/a" if value is None else f"{float(value):.3f}"


def _append_worst_samples_table(
    lines: list[str],
    *,
    title: str,
    ranking_description: str,
    samples: list[dict[str, object]],
    metric_columns: tuple[tuple[str, str], ...],
) -> None:
    lines.extend(["", f"## {title}", "", ranking_description, ""])
    if not samples:
        lines.append("No successfully transcribed samples were available for ranking.")
        return

    headers = ["Sample", "Category", *(label for label, _ in metric_columns)]
    alignments = ["---", "---", *("---:" for _ in metric_columns)]
    lines.extend(
        [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(alignments) + " |",
        ]
    )
    for sample in samples:
        values = [
            _cell(sample.get("sample_id")),
            _cell(sample.get("category")),
            *(_rate(sample.get(metric_key)) for _, metric_key in metric_columns),
        ]
        lines.append("| " + " | ".join(values) + " |")


def _rank_worst_samples(
    samples: list[dict[str, object]],
    *,
    primary_metric: str,
    secondary_metric: str,
) -> list[dict[str, object]]:
    return sorted(
        samples,
        key=lambda sample: (
            float(sample.get(primary_metric, 0.0)),
            float(sample.get(secondary_metric, 0.0)),
        ),
        reverse=True,
    )[:_WORST_SAMPLE_LIMIT]


def build_report(
    config: dict[str, object],
    summary: dict[str, object],
    worst_samples: list[dict[str, object]],
    timestamp_failures: list[dict[str, object]],
    failed_samples: list[dict[str, object]],
    *,
    semantic_worst_samples: list[dict[str, object]] | None = None,
) -> str:
    environment = config["environment"]
    dataset = config["dataset"]
    model = config["model"]
    aggregate = summary["aggregate_metrics"]
    categories = summary["category_metrics"]
    assert isinstance(environment, dict)
    assert isinstance(dataset, dict)
    assert isinstance(model, dict)
    assert isinstance(aggregate, dict)
    assert isinstance(categories, dict)

    hardware = environment.get("hardware", {})
    package_versions = environment.get("package_versions", {})
    assert isinstance(hardware, dict)
    assert isinstance(package_versions, dict)
    lines = [
        "# Vietnamese STT Evaluation Report",
        "",
        f"Run ID: `{_cell(config['run_id'])}`  ",
        f"UTC timestamp: `{_cell(config['timestamp_utc'])}`",
        "",
        "## Environment",
        "",
        f"- Git commit: `{_cell(environment.get('git_commit'))}`",
        f"- VietMeet version: `{_cell(environment.get('application_version'))}`",
        f"- Python: `{_cell(environment.get('python_version'))}`",
        f"- faster-whisper: `{_cell(package_versions.get('faster-whisper'))}`",
        f"- jiwer: `{_cell(package_versions.get('jiwer'))}`",
        (
            f"- Platform: `{_cell(hardware.get('operating_system'))} "
            f"{_cell(hardware.get('os_release'))} / {_cell(hardware.get('machine'))}`"
        ),
        f"- Logical CPUs: `{_cell(hardware.get('logical_cpu_count'))}`",
        f"- CUDA devices detected: `{_cell(hardware.get('cuda_device_count'))}`",
        "",
        "## Dataset description",
        "",
        f"- Dataset version: `{_cell(dataset.get('version'))}`",
        f"- Manifest: `{_cell(dataset.get('manifest_name'))}`",
        f"- Samples: `{_cell(summary.get('sample_count'))}`",
        f"- Categories: `{_cell(dataset.get('categories'))}`",
        "",
        "## Model configuration",
        "",
        f"- Model size: `{_cell(model.get('model_size'))}`",
        f"- Device: `{_cell(model.get('device'))}`",
        f"- Compute type: `{_cell(model.get('compute_type'))}`",
        f"- Language: `{_cell(model.get('language'))}`",
        f"- Beam size: `{_cell(model.get('beam_size'))}`",
        (
            "- VAD filter: `"
            f"{str(config.get('inference_parameters', {}).get('vad_filter', False)).lower()}`"
        ),
        (
            "- Word timestamps: `"
            f"{str(config.get('inference_parameters', {}).get('word_timestamps', False)).lower()}`"
        ),
        "",
        "## Aggregate metrics",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Strict WER | {_rate(aggregate.get('strict_wer'))} |",
        f"| Strict CER | {_rate(aggregate.get('strict_cer'))} |",
        f"| Normalized WER | {_rate(aggregate.get('normalized_wer'))} |",
        f"| Normalized CER | {_rate(aggregate.get('normalized_cer'))} |",
        (f"| Semantic-normalized WER | {_rate(aggregate.get('semantic_normalized_wer'))} |"),
        (f"| Semantic-normalized CER | {_rate(aggregate.get('semantic_normalized_cer'))} |"),
        (
            "| Total audio duration (s) | "
            f"{_seconds(aggregate.get('total_audio_duration_seconds'))} |"
        ),
        (
            "| Total inference duration (s) | "
            f"{_seconds(aggregate.get('total_inference_duration_seconds'))} |"
        ),
        f"| Mean sample latency (s) | {_seconds(aggregate.get('mean_sample_latency_seconds'))} |",
        (
            "| Median sample latency (s) | "
            f"{_seconds(aggregate.get('median_sample_latency_seconds'))} |"
        ),
        f"| Real-time factor | {_rate(aggregate.get('real_time_factor'))} |",
        f"| Failed samples | {_cell(aggregate.get('failed_sample_count'))} |",
        (
            "| Invalid timestamp samples | "
            f"{_cell(aggregate.get('invalid_timestamp_sample_count'))} |"
        ),
        "",
        "Accuracy rates use corpus-level edit counts; they are not means of per-sample rates.",
        (
            "Inference totals and real-time factor use completed inference calls. Sample latency "
            "statistics include every attempted call, including failed attempts."
        ),
        "",
        "## Category metrics",
        "",
        (
            "| Category | Samples | Successful | Failed | Invalid timestamps | Strict WER | "
            "Strict CER | Normalized WER | Normalized CER | Semantic-normalized WER | "
            "Semantic-normalized CER |"
        ),
        ("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"),
    ]
    for category, values in sorted(categories.items()):
        assert isinstance(values, dict)
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(category),
                    _cell(values.get("sample_count")),
                    _cell(values.get("successful_sample_count")),
                    _cell(values.get("failed_sample_count")),
                    _cell(values.get("invalid_timestamp_sample_count")),
                    _rate(values.get("strict_wer")),
                    _rate(values.get("strict_cer")),
                    _rate(values.get("normalized_wer")),
                    _rate(values.get("normalized_cer")),
                    _rate(values.get("semantic_normalized_wer")),
                    _rate(values.get("semantic_normalized_cer")),
                ]
            )
            + " |"
        )

    _append_worst_samples_table(
        lines,
        title="Worst-performing samples",
        ranking_description="Ranked by normalized CER, then strict CER.",
        samples=worst_samples,
        metric_columns=(("Strict CER", "strict_cer"), ("Normalized CER", "normalized_cer")),
    )
    _append_worst_samples_table(
        lines,
        title="Worst-performing samples by semantic-normalized CER",
        ranking_description="Ranked by semantic-normalized CER, then normalized CER.",
        samples=semantic_worst_samples or [],
        metric_columns=(
            ("Normalized CER", "normalized_cer"),
            ("Semantic-normalized CER", "semantic_normalized_cer"),
        ),
    )

    lines.extend(["", "## Timestamp failures", ""])
    if timestamp_failures:
        lines.extend(
            [
                "| Sample | Category | Error codes |",
                "| --- | --- | --- |",
            ]
        )
        for sample in timestamp_failures:
            issues = sample.get("errors", [])
            codes = ", ".join(str(issue.get("code")) for issue in issues if isinstance(issue, dict))
            lines.append(
                f"| {_cell(sample.get('sample_id'))} | {_cell(sample.get('category'))} | "
                f"{_cell(codes)} |"
            )
    else:
        lines.append("No hard timestamp-integrity failures were recorded.")

    lines.extend(
        [
            "",
            "## Error analysis",
            "",
            f"- Inference or duration failures: {len(failed_samples)}",
            f"- Samples with timestamp-integrity errors: {len(timestamp_failures)}",
            "- Detailed edit statistics and normalized text are in `samples.jsonl`.",
            "- Structured failures are in the `errors/` directory.",
            "",
            "## Conclusion",
            "",
            (
                "This run records a reproducible measurement for the configuration and dataset "
                "shown above. It does not establish that this model is better than an unmeasured "
                "alternative. Future comparisons should reuse the same manifest, dataset version, "
                "normalization policy, and timestamp tolerances."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def write_run_artifacts(
    run_directory: Path,
    *,
    config: dict[str, object],
    summary: dict[str, object],
    samples: list[dict[str, object]],
) -> None:
    errors_directory = run_directory / "errors"
    errors_directory.mkdir(parents=True, exist_ok=False)

    successful_samples = [sample for sample in samples if sample.get("status") == "success"]
    normalized_worst_samples = _rank_worst_samples(
        successful_samples,
        primary_metric="normalized_cer",
        secondary_metric="strict_cer",
    )
    normalized_worst_payload = [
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
    semantic_worst_samples = _rank_worst_samples(
        successful_samples,
        primary_metric="semantic_normalized_cer",
        secondary_metric="normalized_cer",
    )
    semantic_worst_payload = [
        {
            "sample_id": sample["sample_id"],
            "category": sample["category"],
            "normalized_cer": sample["normalized_cer"],
            "semantic_normalized_cer": sample["semantic_normalized_cer"],
        }
        for sample in semantic_worst_samples
    ]
    timestamp_failures = [
        {
            "sample_id": sample["sample_id"],
            "category": sample["category"],
            "audio_path": sample["audio_path"],
            "errors": sample["timestamp_validation"]["errors"],  # type: ignore[index]
            "warnings": sample["timestamp_validation"]["warnings"],  # type: ignore[index]
        }
        for sample in successful_samples
        if not sample["timestamp_validation"]["is_valid"]  # type: ignore[index]
    ]
    failed_samples = [
        {
            "sample_id": sample["sample_id"],
            "category": sample["category"],
            "audio_path": sample["audio_path"],
            "error_code": sample["error_code"],
            "error_message": sample["error_message"],
        }
        for sample in samples
        if sample.get("status") == "failed"
    ]

    jsonl = "\n".join(_json_text(sample, indent=None) for sample in samples) + "\n"
    atomic_write_text(run_directory / "config.json", _json_text(config) + "\n")
    atomic_write_text(run_directory / "summary.json", _json_text(summary) + "\n")
    atomic_write_text(run_directory / "samples.jsonl", jsonl)
    atomic_write_text(
        errors_directory / "worst_cer.json",
        _json_text(normalized_worst_payload) + "\n",
    )
    atomic_write_text(
        errors_directory / "timestamp_failures.json",
        _json_text(timestamp_failures) + "\n",
    )
    atomic_write_text(
        errors_directory / "failed_samples.json",
        _json_text(failed_samples) + "\n",
    )
    report = build_report(
        config,
        summary,
        normalized_worst_payload,
        timestamp_failures,
        failed_samples,
        semantic_worst_samples=semantic_worst_payload,
    )
    atomic_write_text(run_directory / "report.md", report)
