import asyncio
from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import Meeting, MeetingStatus, TranscriptSegment


class ASGITestClient:
    def get(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.get(url)

        return asyncio.run(request())


def _client_with_session(session: Session) -> ASGITestClient:
    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    return ASGITestClient()


def _completed_meeting(*, title: str | None = "Kế hoạch quý / 2026") -> Meeting:
    return Meeting(
        title=title,
        original_filename="weekly-sync.wav",
        audio_path=f"{uuid4()}.wav",
        duration_seconds=3723.4,
        transcription_model="small",
        transcription_completed_at=datetime(2026, 7, 30, 9, 0, tzinfo=UTC),
        status=MeetingStatus.COMPLETED,
    )


def _segments(meeting: Meeting) -> list[TranscriptSegment]:
    first = TranscriptSegment(
        meeting=meeting,
        sequence_number=1,
        start_time=8,
        end_time=15.2,
        text="Nội dung hiện tại.",
        original_text="Nội dung gốc.",
        is_edited=True,
    )
    second = TranscriptSegment(
        meeting=meeting,
        sequence_number=0,
        start_time=2,
        end_time=7.5,
        text="Xin chào, tiếng Việt.",
        original_text="Xin chào.",
        is_edited=True,
    )
    return [first, second]


def test_exports_all_formats_with_current_text_and_safe_headers(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _completed_meeting()
        segments = _segments(meeting)
        session.add_all([meeting, *segments])
        session.commit()
        original_texts = [segment.text for segment in segments]
        client = _client_with_session(session)
        try:
            txt = client.get(f"/api/v1/meetings/{meeting.id}/exports/txt")
            srt = client.get(f"/api/v1/meetings/{meeting.id}/exports/srt")
            payload = client.get(f"/api/v1/meetings/{meeting.id}/exports/json")
        finally:
            app.dependency_overrides.clear()

        session.expire_all()
        persisted = (
            session.query(TranscriptSegment)
            .filter_by(meeting_id=meeting.id)
            .order_by(TranscriptSegment.sequence_number)
            .all()
        )

    assert txt.status_code == 200
    assert txt.headers["content-type"] == "text/plain; charset=utf-8"
    assert txt.headers["cache-control"] == "no-store"
    assert txt.headers["x-content-type-options"] == "nosniff"
    assert txt.headers["content-disposition"].startswith('attachment; filename="vietmeet-')
    assert "/" not in txt.headers["content-disposition"]
    assert txt.content.decode("utf-8") == (
        "[00:00:02 - 00:00:07]\nXin chào, tiếng Việt.\n\n"
        "[00:00:08 - 00:00:15]\nNội dung hiện tại.\n"
    )

    assert srt.status_code == 200
    assert srt.headers["content-type"] == "application/x-subrip; charset=utf-8"
    assert srt.content.decode("utf-8") == (
        "1\n00:00:02,000 --> 00:00:07,500\nXin chào, tiếng Việt.\n\n"
        "2\n00:00:08,000 --> 00:00:15,200\nNội dung hiện tại.\n"
    )

    assert payload.status_code == 200
    assert payload.headers["content-type"] == "application/json; charset=utf-8"
    json_body = payload.json()
    assert json_body["meeting"]["id"] == str(meeting.id)
    assert [segment["index"] for segment in json_body["segments"]] == [0, 1]
    assert [segment["text"] for segment in json_body["segments"]] == [
        "Xin chào, tiếng Việt.",
        "Nội dung hiện tại.",
    ]
    assert "original_text" not in json_body["segments"][0]
    assert "audio_path" not in json_body["meeting"]
    assert "processed_audio_path" not in json_body["meeting"]
    assert {segment.text for segment in persisted} == set(original_texts)


def test_export_errors_are_safe_and_non_mutating(sqlite_engine: Engine) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        missing_id = uuid4()
        pending = _completed_meeting()
        pending.status = MeetingStatus.PROCESSING
        empty = _completed_meeting(title=None)
        session.add_all([pending, empty])
        session.commit()
        client = _client_with_session(session)
        try:
            missing = client.get(f"/api/v1/meetings/{missing_id}/exports/txt")
            not_ready = client.get(f"/api/v1/meetings/{pending.id}/exports/txt")
            empty_response = client.get(f"/api/v1/meetings/{empty.id}/exports/srt")
            invalid_format = client.get(f"/api/v1/meetings/{empty.id}/exports/html")
        finally:
            app.dependency_overrides.clear()

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "meeting_not_found"
    assert not_ready.status_code == 409
    assert not_ready.json()["error"]["code"] == "transcript_export_not_ready"
    assert empty_response.status_code == 409
    assert empty_response.json()["error"]["code"] == "transcript_export_empty"
    assert invalid_format.status_code == 422
    assert invalid_format.json()["error"]["code"] == "transcript_export_format_not_supported"
    assert "Traceback" not in invalid_format.text
