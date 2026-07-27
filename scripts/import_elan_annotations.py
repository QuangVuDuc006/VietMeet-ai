"""Import ELAN segments, upserting canonical output or replacing one generated excerpt file."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import TypeVar

from pydantic import BaseModel, ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from vietmeet.evaluation.real_meeting.elan import import_eaf  # noqa: E402
from vietmeet.evaluation.real_meeting.privacy import (  # noqa: E402
    ValidatedPrivateLocation,
    validate_private_root,
)
from vietmeet.evaluation.real_meeting.run_state import _atomic_write  # noqa: E402
from vietmeet.evaluation.real_meeting.schema import (  # noqa: E402
    ExcerptRecord,
    SegmentRecord,
    SpeakerRecord,
)

_Record = TypeVar("_Record", bound=BaseModel)
_CANONICAL_SEGMENT_OUTPUT = PurePosixPath("manifests/segments.jsonl")
_FIXED_PRIVATE_INPUTS = (
    PurePosixPath("dataset.json"),
    PurePosixPath("manifests/meetings.jsonl"),
    PurePosixPath("manifests/excerpts.jsonl"),
    PurePosixPath("manifests/speakers.jsonl"),
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import a private ELAN annotation into deterministic segment JSONL."
    )
    parser.add_argument("--private-root", type=Path, required=True)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--meeting-id", required=True)
    parser.add_argument("--excerpt-id", required=True)
    parser.add_argument("--eaf", required=True)
    parser.add_argument("--output", required=True)
    return parser


def _load_jsonl(
    location: ValidatedPrivateLocation, path: PurePosixPath, model: type[_Record]
) -> tuple[_Record, ...]:
    text = location.read_text(path)
    if not text:
        raise ValueError("required private manifest is empty")
    records: list[_Record] = []
    for line in text.splitlines():
        if not line:
            raise ValueError("required private manifest contains an empty record")
        records.append(model.model_validate_json(line, strict=True))
    return tuple(records)


def _jsonl_bytes(records: Sequence[BaseModel]) -> bytes:
    return "".join(
        json.dumps(
            record.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n"
        for record in records
    ).encode("utf-8")


def _segment_order_key(segment: SegmentRecord) -> tuple[str, int, int, str, str, str]:
    return (
        segment.meeting_id,
        segment.start_ms,
        segment.end_ms,
        segment.speaker_id,
        segment.segment_id,
        segment.excerpt_id,
    )


def _require_unique_segment_ids(records: Sequence[SegmentRecord]) -> None:
    seen: set[str] = set()
    for record in records:
        if record.segment_id in seen:
            raise ValueError("segment manifest identifiers must be globally unique")
        seen.add(record.segment_id)


def _load_existing_segments(
    location: ValidatedPrivateLocation,
) -> tuple[SegmentRecord, ...]:
    try:
        records = _load_jsonl(location, _CANONICAL_SEGMENT_OUTPUT, SegmentRecord)
    except FileNotFoundError:
        return ()
    _require_unique_segment_ids(records)
    return records


def _upsert_excerpt_segments(
    existing: Sequence[SegmentRecord],
    replacement: Sequence[SegmentRecord],
    excerpt_id: str,
) -> tuple[SegmentRecord, ...]:
    _require_unique_segment_ids(existing)
    _require_unique_segment_ids(replacement)
    combined = tuple(record for record in existing if record.excerpt_id != excerpt_id) + tuple(
        replacement
    )
    _require_unique_segment_ids(combined)
    return tuple(sorted(combined, key=_segment_order_key))


def _validated_output_path(
    location: ValidatedPrivateLocation,
    output: PurePosixPath,
    eaf: PurePosixPath,
) -> PurePosixPath:
    """Allow the canonical full manifest or a selected-excerpt-only generated artifact."""

    resolved_output = location.resolve_output(output)
    is_canonical = output == _CANONICAL_SEGMENT_OUTPUT
    is_generated = len(output.parts) > 1 and output.parts[0] == "generated"
    if not is_canonical and not is_generated:
        raise ValueError("ELAN output must use the generated output boundary")

    normalized_output = os.path.normcase(str(resolved_output))
    for protected in (*_FIXED_PRIVATE_INPUTS, eaf):
        resolved_protected = location.resolve_output(protected)
        if normalized_output == os.path.normcase(str(resolved_protected)):
            raise ValueError("ELAN output cannot replace a private input")
    return output


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        location = validate_private_root(arguments.private_root, arguments.repository_root)
        eaf_path = PurePosixPath(arguments.eaf)
        output = _validated_output_path(
            location,
            PurePosixPath(arguments.output),
            eaf_path,
        )
        excerpts = _load_jsonl(location, PurePosixPath("manifests/excerpts.jsonl"), ExcerptRecord)
        speakers = _load_jsonl(location, PurePosixPath("manifests/speakers.jsonl"), SpeakerRecord)
        matches = [
            excerpt
            for excerpt in excerpts
            if excerpt.excerpt_id == arguments.excerpt_id
            and excerpt.meeting_id == arguments.meeting_id
        ]
        if len(matches) != 1:
            raise ValueError("requested excerpt contract is unavailable")
        excerpt = matches[0]
        meeting_speakers = tuple(
            speaker for speaker in speakers if speaker.meeting_id == arguments.meeting_id
        )
        existing_segments = (
            _load_existing_segments(location) if output == _CANONICAL_SEGMENT_OUTPUT else ()
        )
        imported_segments = import_eaf(
            location,
            eaf_path,
            excerpt,
            meeting_speakers,
        )
        output_segments = (
            _upsert_excerpt_segments(existing_segments, imported_segments, excerpt.excerpt_id)
            if output == _CANONICAL_SEGMENT_OUTPUT
            else imported_segments
        )
        if output.parent != PurePosixPath("."):
            location.create_output_directory(output.parent)
        _atomic_write(location, output, _jsonl_bytes(output_segments))
    except (FileNotFoundError, OSError, TypeError, ValidationError, ValueError):
        print("ELAN import failed.", file=sys.stderr)
        return 2
    print(f"Imported {len(imported_segments)} ELAN annotation segment(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
