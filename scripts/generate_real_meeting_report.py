"""Generate a synthetic-safe aggregate real-meeting benchmark report.

The input is deliberately a small serialized reporting fixture, not an
evaluation orchestrator checkpoint. It must contain only the documented
aggregate fields; the script never prints input contents or private paths.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from vietmeet.evaluation.metrics import EditStatistics  # noqa: E402
from vietmeet.evaluation.real_meeting.privacy import validate_private_root  # noqa: E402
from vietmeet.evaluation.real_meeting.reporting import (  # noqa: E402
    BenchmarkResult,
    validate_public_artifacts,
    write_private_report,
    write_public_report,
)
from vietmeet.evaluation.real_meeting.schema import RunRecord  # noqa: E402
from vietmeet.evaluation.real_meeting.scoring import (  # noqa: E402
    AccuracyRates,
    AccuracySummary,
    ErrorAnalysis,
)
from vietmeet.evaluation.real_meeting.slices import SliceReport  # noqa: E402


class _CliParseError(Exception):
    pass


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _CliParseError from None

    def exit(self, status: int = 0, message: str | None = None) -> None:
        raise _CliParseError from None


def _parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(description=__doc__, add_help=False)
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="serialized synthetic aggregate input",
    )
    parser.add_argument(
        "--public-output",
        type=Path,
        required=True,
        help="explicit public output root",
    )
    parser.add_argument("--private-root", type=Path, help="validated private output root")
    parser.add_argument(
        "--repository-root",
        type=Path,
        help="repository root, required with --private-root",
    )
    parser.add_argument("--private-output", type=PurePosixPath, help="private relative report path")
    return parser


def _rates(value: object) -> AccuracyRates | None:
    if value is None:
        return None
    if not isinstance(value, Mapping) or set(value) != {
        "normalized_wer",
        "normalized_cer",
        "semantic_normalized_wer",
        "semantic_normalized_cer",
    }:
        raise ValueError("invalid aggregate metrics")
    return AccuracyRates(**dict(value))


def _result_from_serialized(payload: object) -> BenchmarkResult:
    if not isinstance(payload, Mapping) or set(payload) != {
        "run",
        "accuracy",
        "private_meeting_material",
    }:
        raise ValueError("invalid serialized report input")
    raw_accuracy = payload["accuracy"]
    if not isinstance(raw_accuracy, Mapping) or set(raw_accuracy) != {
        "meeting_count",
        "duration_ms",
        "frozen_failures",
        "headline_metrics",
    }:
        raise ValueError("invalid serialized report input")
    duration_ms = raw_accuracy["duration_ms"]
    if type(duration_ms) is not int or duration_ms <= 0:
        raise ValueError("invalid serialized report input")
    zero = EditStatistics(0, 0, 0, 0)
    summary = AccuracySummary(
        meeting_count=raw_accuracy["meeting_count"],
        frozen_failures=raw_accuracy["frozen_failures"],
        headline_metrics=_rates(raw_accuracy["headline_metrics"]),
        meeting_macro=None,
        meeting_median=None,
        meeting_worst=None,
        normalized_words=zero,
        normalized_characters=zero,
        semantic_normalized_words=zero,
        semantic_normalized_characters=zero,
        error_analysis=ErrorAnalysis((), (), (), 0),
    )
    return BenchmarkResult(
        run_record=RunRecord.model_validate_json(json.dumps(payload["run"])),
        accuracy_summary=summary,
        slice_reports=(
            SliceReport(
                "real-meeting-slices-v1",
                "__overall__",
                "__all__",
                summary.meeting_count,
                duration_ms,
                False,
                summary,
            ),
        ),
        performance_summary=None,
        resource_summary=None,
        private_meeting_material=payload["private_meeting_material"],
    )


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except _CliParseError:
        print("report_generation_failed", file=sys.stderr)
        return 2
    if (args.private_root is None) != (args.repository_root is None) or (
        args.private_root is None
    ) != (args.private_output is None):
        print("report_generation_failed", file=sys.stderr)
        return 2
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        result = _result_from_serialized(payload)
        public_records = write_public_report(result, args.public_output)
        issues = validate_public_artifacts(args.public_output)
        if args.private_root is not None:
            location = validate_private_root(args.private_root, args.repository_root)
            write_private_report(result, location, args.private_output)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        print("report_generation_failed", file=sys.stderr)
        return 1
    print(
        "public_artifacts="
        + ",".join(record.relative_path.as_posix() for record in public_records)
        + f" validation_issues={len(issues)}"
    )
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
