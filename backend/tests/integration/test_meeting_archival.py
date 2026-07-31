import asyncio
from collections.abc import Generator
from datetime import datetime
from uuid import uuid4

import httpx
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import Meeting, MeetingStatus


class ASGITestClient:
    def post(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.post(url)

        return asyncio.run(request())


def _client_with_session(session: Session) -> ASGITestClient:
    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    return ASGITestClient()


def _meeting(status: MeetingStatus) -> Meeting:
    return Meeting(
        title="Planning",
        original_filename="planning.wav",
        audio_path=f"{uuid4()}.wav",
        duration_seconds=45,
        status=status,
        created_at=datetime(2026, 7, 31, 9, 0, 0),
        updated_at=datetime(2026, 7, 31, 9, 0, 0),
    )


def test_archive_and_restore_terminal_meeting_are_idempotent(
    sqlite_engine: Engine,
) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(MeetingStatus.COMPLETED)
        session.add(meeting)
        session.commit()
        client = _client_with_session(session)
        try:
            archived = client.post(f"/api/v1/meetings/{meeting.id}/archive")
            archived_again = client.post(f"/api/v1/meetings/{meeting.id}/archive")
            restored = client.post(f"/api/v1/meetings/{meeting.id}/restore")
            restored_again = client.post(f"/api/v1/meetings/{meeting.id}/restore")
        finally:
            app.dependency_overrides.clear()

        persisted = session.scalar(select(Meeting).where(Meeting.id == meeting.id))

    assert archived.status_code == 200
    assert archived.json()["meeting_id"] == str(meeting.id)
    assert archived.json()["archived_at"] is not None
    assert archived_again.json()["archived_at"] == archived.json()["archived_at"]
    assert restored.status_code == 200
    assert restored.json()["archived_at"] is None
    assert restored_again.json()["archived_at"] is None
    assert persisted is not None and persisted.archived_at is None


def test_archive_rejects_active_and_missing_meetings(sqlite_engine: Engine) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(MeetingStatus.PROCESSING)
        session.add(meeting)
        session.commit()
        client = _client_with_session(session)
        try:
            active_response = client.post(f"/api/v1/meetings/{meeting.id}/archive")
            missing_response = client.post(f"/api/v1/meetings/{uuid4()}/archive")
        finally:
            app.dependency_overrides.clear()

    assert active_response.status_code == 409
    assert active_response.json()["error"]["code"] == "meeting_archive_in_progress"
    assert missing_response.status_code == 404
    assert missing_response.json()["error"]["code"] == "meeting_not_found"
