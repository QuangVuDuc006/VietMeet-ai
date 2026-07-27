"""Compare the frozen legacy STT run with both chunked benchmark candidates."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from vietmeet.evaluation.comparison import (  # noqa: E402
    ComparisonError,
    compare_stt_runs,
    write_comparison_artifacts,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare completed STT evaluation runs.")
    parser.add_argument("--baseline-run", type=Path, required=True)
    parser.add_argument("--chunked-no-vad-run", type=Path, required=True)
    parser.add_argument("--chunked-vad-run", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser


def _output_is_an_input(output_directory: Path, input_directories: Sequence[Path]) -> bool:
    output = output_directory.expanduser().resolve()
    return any(
        output == directory.expanduser().resolve()
        or output.is_relative_to(directory.expanduser().resolve())
        for directory in input_directories
    )


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    input_runs = (
        arguments.baseline_run,
        arguments.chunked_no_vad_run,
        arguments.chunked_vad_run,
    )
    if _output_is_an_input(arguments.output_dir, input_runs):
        print(
            "Comparison output directory must not be an input run directory or its descendant.",
            file=sys.stderr,
        )
        return 2
    try:
        comparison = compare_stt_runs(*input_runs)
        write_comparison_artifacts(comparison, arguments.output_dir)
    except (ComparisonError, OSError) as exc:
        print(f"STT comparison failed: {exc}", file=sys.stderr)
        return 2
    print(f"Comparison artifacts: {arguments.output_dir.expanduser().resolve()}")
    return 0 if comparison["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
