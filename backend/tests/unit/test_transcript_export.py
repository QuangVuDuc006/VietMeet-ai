import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vietmeet.services.transcript_export import (
    TranscriptExportValidationError,
    build_safe_export_filename,
    format_srt_timestamp,
    format_transcript_json,
    format_transcript_srt,
    format_transcript_txt,
)


def _segment(
    *,
    sequence_number: int,
    start_time: float,
    end_time: float,
    text: str,
    is_edited: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        sequence_number=sequence_number,
        start_time=start_time,
        end_time=end_time,
        text=text,
        is_edited=is_edited,
        updated_at=datetime(2026, 7, 30, 9, 0, tzinfo=UTC),
    )


def _meeting() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        title="Kế hoạch / quý: 2026",
        original_filename="meeting.wav",
        duration_seconds=3723.4,
        audio_path="../private/source.wav",
        processed_audio_path="/private/processed.wav",
        created_at=datetime(2026, 7, 29, 10, 0, tzinfo=UTC),
        transcription_completed_at=datetime(2026, 7, 29, 10, 3, tzinfo=UTC),
    )


def test_txt_uses_current_unicode_text_and_stable_input_order() -> None:
    segments = [
        _segment(sequence_number=0, start_time=2, end_time=7.5, text="Đã chỉnh sửa."),
        _segment(sequence_number=1, start_time=8, end_time=15.2, text="Tiếng Việt."),
    ]

    assert format_transcript_txt(segments) == (
        "[00:00:02 - 00:00:07]\nĐã chỉnh sửa.\n\n[00:00:08 - 00:00:15]\nTiếng Việt.\n"
    )


def test_srt_formats_milliseconds_and_long_audio() -> None:
    segments = [
        _segment(
            sequence_number=5,
            start_time=3600.125,
            end_time=3661.5,
            text="Xin chào.",
        ),
        _segment(sequence_number=6, start_time=3662, end_time=3663.2, text="Kết thúc."),
    ]

    assert format_srt_timestamp(3600.125) == "01:00:00,125"
    assert format_transcript_srt(segments) == (
        "1\n01:00:00,125 --> 01:01:01,500\nXin chào.\n\n"
        "2\n01:01:02,000 --> 01:01:03,200\nKết thúc.\n"
    )


@pytest.mark.parametrize(
    "start_time,end_time",
    [(-0.1, 1), (float("nan"), 1), (2, 1), (1, float("inf"))],
)
def test_invalid_timestamps_fail_export(start_time: float, end_time: float) -> None:
    segment = _segment(
        sequence_number=0,
        start_time=start_time,
        end_time=end_time,
        text="Nội dung.",
    )

    with pytest.raises(TranscriptExportValidationError):
        format_transcript_srt([segment])


def test_json_schema_excludes_internal_paths_and_original_text() -> None:
    meeting = _meeting()
    segment = _segment(
        sequence_number=0,
        start_time=2,
        end_time=7.5,
        text="Bản ghi đã sửa.",
        is_edited=True,
    )
    segment.original_text = "Bản ghi gốc không được xuất."

    payload = json.loads(format_transcript_json(meeting, [segment]))

    assert payload == {
        "meeting": {
            "id": str(meeting.id),
            "title": meeting.title,
            "original_filename": meeting.original_filename,
            "duration_seconds": meeting.duration_seconds,
            "created_at": "2026-07-29T10:00:00+00:00",
            "completed_at": "2026-07-29T10:03:00+00:00",
        },
        "segments": [
            {
                "id": str(segment.id),
                "index": 0,
                "start_time": 2.0,
                "end_time": 7.5,
                "text": "Bản ghi đã sửa.",
                "is_edited": True,
                "updated_at": "2026-07-30T09:00:00+00:00",
            }
        ],
    }
    assert "original_text" not in payload["segments"][0]
    assert "audio_path" not in json.loads(format_transcript_json(meeting, [segment]))["meeting"]


def test_filename_is_basename_only_and_ascii_safe() -> None:
    filename = build_safe_export_filename(
        "../meeting/../../danger",
        "txt",
        title="../Kế hoạch quý",
    )

    assert "/" not in filename
    assert "\\" not in filename
    assert filename.endswith("-transcript.txt")
    assert filename.startswith("vietmeet-")
