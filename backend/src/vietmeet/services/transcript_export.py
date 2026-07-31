"""Generate downloadable transcript representations without persisting export files."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from vietmeet.api.models import Meeting, TranscriptSegment

TranscriptExportFormat = Literal["txt", "srt", "json"]
SUPPORTED_EXPORT_FORMATS: frozenset[str] = frozenset({"txt", "srt", "json"})


class TranscriptExportValidationError(ValueError):
    """Raised when stored transcript data cannot be represented safely."""


@dataclass(frozen=True, slots=True)
class TranscriptExportPayload:
    """In-memory response body and metadata for one transcript export."""

    content: bytes
    media_type: str
    filename: str


def _normalize_text(text: str) -> str:
    """Use LF consistently while keeping the current transcript wording intact."""

    return text.replace("\r\n", "\n").replace("\r", "\n")


def _checked_timestamp(value: object, *, field: str, segment_id: object) -> float:
    if isinstance(value, bool):
        raise TranscriptExportValidationError(
            f"Segment {segment_id} has an invalid {field} timestamp."
        )
    try:
        timestamp = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise TranscriptExportValidationError(
            f"Segment {segment_id} has an invalid {field} timestamp."
        ) from exc
    if not math.isfinite(timestamp) or timestamp < 0:
        raise TranscriptExportValidationError(
            f"Segment {segment_id} has an invalid {field} timestamp."
        )
    return timestamp


def _validate_segment(segment: TranscriptSegment) -> tuple[float, float, str]:
    start_time = _checked_timestamp(
        segment.start_time,
        field="start",
        segment_id=segment.id,
    )
    end_time = _checked_timestamp(
        segment.end_time,
        field="end",
        segment_id=segment.id,
    )
    if end_time < start_time:
        raise TranscriptExportValidationError(f"Segment {segment.id} ends before it starts.")
    if not isinstance(segment.text, str):
        raise TranscriptExportValidationError(f"Segment {segment.id} has invalid transcript text.")
    return start_time, end_time, _normalize_text(segment.text)


def _validate_segments(
    segments: Sequence[TranscriptSegment],
) -> list[tuple[TranscriptSegment, float, float, str]]:
    validated: list[tuple[TranscriptSegment, float, float, str]] = []
    for segment in sorted(segments, key=_segment_sort_key):
        start_time, end_time, text = _validate_segment(segment)
        validated.append((segment, start_time, end_time, text))
    return validated


def _segment_sort_key(segment: TranscriptSegment) -> tuple[bool, int, float, str]:
    sequence_number = getattr(segment, "sequence_number", None)
    valid_sequence = isinstance(sequence_number, int) and not isinstance(sequence_number, bool)
    sequence_key = sequence_number if valid_sequence else 0

    raw_start_time = getattr(segment, "start_time", None)
    try:
        start_time = float(raw_start_time)
    except (TypeError, ValueError, OverflowError):
        start_time = math.inf
    if not math.isfinite(start_time):
        start_time = math.inf

    return (
        not valid_sequence,
        sequence_key,
        start_time,
        str(getattr(segment, "id", "")),
    )


def _format_clock(seconds: float) -> str:
    """Format whole elapsed seconds for the human-readable TXT representation."""

    total_seconds = int(seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d}"


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as an SRT timestamp, preserving durations over one hour."""

    timestamp = _checked_timestamp(seconds, field="segment", segment_id="unknown")
    total_milliseconds = int(round(timestamp * 1000))
    hours, remainder = divmod(total_milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds_part, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d},{milliseconds:03d}"


def format_transcript_txt(segments: Sequence[TranscriptSegment]) -> str:
    """Return a readable UTF-8 transcript with one timestamp block per segment."""

    entries = []
    for _, start_time, end_time, text in _validate_segments(segments):
        entries.append(f"[{_format_clock(start_time)} - {_format_clock(end_time)}]\n{text}")
    return ("\n\n".join(entries) + "\n") if entries else ""


def format_transcript_srt(segments: Sequence[TranscriptSegment]) -> str:
    """Return a standards-compatible SRT document."""

    entries = []
    for index, (_, start_time, end_time, text) in enumerate(
        _validate_segments(segments),
        start=1,
    ):
        entries.append(
            f"{index}\n"
            f"{format_srt_timestamp(start_time)} --> {format_srt_timestamp(end_time)}\n"
            f"{text}"
        )
    return ("\n\n".join(entries) + "\n") if entries else ""


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def format_transcript_json(
    meeting: Meeting,
    segments: Sequence[TranscriptSegment],
) -> str:
    """Return the public export schema without internal paths or original text."""

    validated = _validate_segments(segments)
    payload = {
        "meeting": {
            "id": str(meeting.id),
            "title": meeting.title,
            "original_filename": meeting.original_filename,
            "duration_seconds": meeting.duration_seconds,
            "created_at": _isoformat(meeting.created_at),
            "completed_at": _isoformat(meeting.transcription_completed_at),
        },
        "segments": [
            {
                "id": str(segment.id),
                "index": segment.sequence_number,
                "start_time": start_time,
                "end_time": end_time,
                "text": text,
                "is_edited": segment.is_edited,
                "updated_at": _isoformat(segment.updated_at),
            }
            for segment, start_time, end_time, text in validated
        ],
    }
    return f"{json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)}\n"


def _safe_title_slug(title: str | None) -> str | None:
    if not title:
        return None
    normalized = unicodedata.normalize("NFKD", title)
    ascii_title = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", ascii_title)
    slug = re.sub(r"-{2,}", "-", slug).strip(" .-_")
    return slug[:64] or None


def build_safe_export_filename(
    meeting_id: UUID | str,
    export_format: TranscriptExportFormat,
    *,
    title: str | None = None,
) -> str:
    """Build an ASCII, basename-only attachment filename."""

    short_id = re.sub(r"[^A-Za-z0-9]", "", str(meeting_id))[:8] or "meeting"
    safe_title = _safe_title_slug(title)
    title_part = f"-{safe_title}" if safe_title else ""
    return f"vietmeet-{short_id}{title_part}-transcript.{export_format}"


def build_transcript_export(
    meeting: Meeting,
    segments: Sequence[TranscriptSegment],
    export_format: TranscriptExportFormat,
) -> TranscriptExportPayload:
    """Format one export and attach its safe HTTP metadata."""

    if export_format not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(f"Unsupported transcript export format: {export_format}")

    if export_format == "txt":
        body = format_transcript_txt(segments)
        media_type = "text/plain; charset=utf-8"
    elif export_format == "srt":
        body = format_transcript_srt(segments)
        media_type = "application/x-subrip; charset=utf-8"
    else:
        body = format_transcript_json(meeting, segments)
        media_type = "application/json; charset=utf-8"

    return TranscriptExportPayload(
        content=body.encode("utf-8"),
        media_type=media_type,
        filename=build_safe_export_filename(
            meeting.id,
            export_format,
            title=meeting.title,
        ),
    )
