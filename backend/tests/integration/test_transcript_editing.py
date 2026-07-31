import asyncio
from collections.abc import Generator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import Meeting, MeetingStatus, TranscriptSegment


class ASGITestClient:
    def request(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(request())

    def get(self, url: str) -> httpx.Response:
        return self.request("GET", url)

    def patch(self, url: str, *, json: dict[str, object]) -> httpx.Response:
        return self.request("PATCH", url, json=json)


def _client_with_session(session: Session) -> ASGITestClient:
    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    return ASGITestClient()


def _meeting(*, status: MeetingStatus = MeetingStatus.COMPLETED) -> Meeting:
    completed_at = datetime(2026, 7, 30, 9, 0, tzinfo=UTC)
    return Meeting(
        original_filename=f"{uuid4()}.wav",
        audio_path=f"{uuid4()}.wav",
        language="vi",
        transcription_model="small",
        transcription_completed_at=completed_at,
        status=status,
    )


def _segment(
    meeting: Meeting,
    *,
    text: str = "Nội dung ban đầu.",
    sequence_number: int = 0,
) -> TranscriptSegment:
    return TranscriptSegment(
        meeting=meeting,
        sequence_number=sequence_number,
        start_time=float(sequence_number),
        end_time=float(sequence_number + 1),
        text=text,
        original_text=text,
        confidence=0.95,
    )


def _segment_url(meeting_id: UUID, segment_id: UUID) -> str:
    return f"/api/v1/meetings/{meeting_id}/transcript/segments/{segment_id}"


def test_updates_segment_with_trimmed_text_and_returns_edit_metadata(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting)
        session.add_all([meeting, segment])
        session.commit()
        original_updated_at = segment.updated_at
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "  Nội dung đã sửa.  "},
            )
        finally:
            app.dependency_overrides.clear()

        session.expire_all()
        persisted = session.get(TranscriptSegment, segment.id)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": str(segment.id),
        "sequence_number": 0,
        "start_time": 0.0,
        "end_time": 1.0,
        "text": "Nội dung đã sửa.",
        "original_text": "Nội dung ban đầu.",
        "is_edited": True,
        "updated_at": response.json()["updated_at"],
    }
    assert persisted is not None
    assert persisted.text == "Nội dung đã sửa."
    assert persisted.original_text == "Nội dung ban đầu."
    assert persisted.is_edited is True
    assert persisted.updated_at.replace(tzinfo=UTC) > original_updated_at


def test_preserves_first_original_across_edits_and_marks_a_revert(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting, text="Bản gốc.")
        session.add_all([meeting, segment])
        session.commit()
        client = _client_with_session(session)
        try:
            first = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Bản sửa thứ nhất."},
            )
            second = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Bản sửa thứ hai."},
            )
            reverted = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Bản gốc."},
            )
        finally:
            app.dependency_overrides.clear()

    assert first.status_code == second.status_code == reverted.status_code == 200
    assert first.json()["original_text"] == "Bản gốc."
    assert second.json()["original_text"] == "Bản gốc."
    assert second.json()["is_edited"] is True
    assert reverted.json()["original_text"] == "Bản gốc."
    assert reverted.json()["is_edited"] is False


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "transcript_text_empty"),
        ("   \n\t", "transcript_text_empty"),
        ("a" * 10_001, "transcript_text_too_long"),
    ],
)
def test_rejects_invalid_text(
    sqlite_engine: Engine,
    text: str,
    code: str,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting)
        session.add_all([meeting, segment])
        session.commit()
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": text},
            )
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_returns_not_found_for_missing_meeting(sqlite_engine: Engine) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(uuid4(), uuid4()),
                json={"text": "Nội dung."},
            )
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "meeting_not_found"


def test_returns_not_found_for_missing_or_cross_meeting_segment(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        first_meeting = _meeting()
        second_meeting = _meeting()
        second_segment = _segment(second_meeting)
        session.add_all([first_meeting, second_meeting, second_segment])
        session.commit()
        client = _client_with_session(session)
        try:
            missing = client.patch(
                _segment_url(first_meeting.id, uuid4()),
                json={"text": "Nội dung."},
            )
            cross_meeting = client.patch(
                _segment_url(first_meeting.id, second_segment.id),
                json={"text": "Không được phép."},
            )
        finally:
            app.dependency_overrides.clear()

    assert missing.status_code == cross_meeting.status_code == 404
    assert missing.json()["error"]["code"] == "transcript_segment_not_found"
    assert cross_meeting.json()["error"]["code"] == "transcript_segment_not_found"


@pytest.mark.parametrize(
    "meeting_status",
    [MeetingStatus.PENDING, MeetingStatus.PROCESSING, MeetingStatus.FAILED],
)
def test_rejects_editing_a_non_completed_meeting(
    sqlite_engine: Engine,
    meeting_status: MeetingStatus,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(status=meeting_status)
        segment = _segment(meeting)
        session.add_all([meeting, segment])
        session.commit()
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Nội dung."},
            )
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "transcript_not_editable"


def test_get_transcript_exposes_segment_identity_and_edit_metadata(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting)
        session.add_all([meeting, segment])
        session.commit()
        client = _client_with_session(session)
        try:
            response = client.get(f"/api/v1/meetings/{meeting.id}/transcript")
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["segments"][0] == {
        "id": str(segment.id),
        "sequence_number": 0,
        "start_time": 0.0,
        "end_time": 1.0,
        "text": "Nội dung ban đầu.",
        "original_text": "Nội dung ban đầu.",
        "is_edited": False,
        "updated_at": segment.updated_at.isoformat().replace("+00:00", "Z"),
    }


def test_does_not_change_timing_or_sequence_number(sqlite_engine: Engine) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting, sequence_number=4)
        session.add_all([meeting, segment])
        session.commit()
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Chỉ sửa nội dung."},
            )
        finally:
            app.dependency_overrides.clear()

        session.expire_all()
        persisted = session.scalar(
            select(TranscriptSegment).where(TranscriptSegment.id == segment.id)
        )

    assert response.status_code == 200
    assert persisted is not None
    assert persisted.sequence_number == 4
    assert persisted.start_time == 4.0
    assert persisted.end_time == 5.0


def test_rolls_back_and_returns_a_safe_error_when_commit_fails(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting()
        segment = _segment(meeting)
        session.add_all([meeting, segment])
        session.commit()

        def fail_commit() -> None:
            raise RuntimeError("database secret")

        monkeypatch.setattr(session, "commit", fail_commit)
        client = _client_with_session(session)
        try:
            response = client.patch(
                _segment_url(meeting.id, segment.id),
                json={"text": "Nội dung chưa được lưu."},
            )
        finally:
            app.dependency_overrides.clear()

        persisted = session.get(TranscriptSegment, segment.id)

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "transcript_segment_update_failed",
            "message": "The transcript segment could not be updated.",
        }
    }
    assert "secret" not in response.text
    assert persisted is not None
    assert persisted.text == "Nội dung ban đầu."
