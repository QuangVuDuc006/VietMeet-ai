import asyncio
from collections.abc import Generator
from datetime import datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)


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


def _meeting(
    *,
    title: str | None,
    created_at: datetime,
    status: MeetingStatus = MeetingStatus.PENDING,
) -> Meeting:
    return Meeting(
        title=title,
        original_filename=f"{title or 'untitled'}.wav",
        audio_path=f"{uuid4()}.wav",
        duration_seconds=90.5,
        status=status,
        created_at=created_at,
        updated_at=created_at,
    )


def _job(
    meeting: Meeting,
    *,
    created_at: datetime,
    status: ProcessingJobStatus,
    stage: str,
    progress: int,
    error_code: str | None = None,
    error_message: str | None = None,
) -> ProcessingJob:
    return ProcessingJob(
        meeting=meeting,
        status=status,
        stage=stage,
        progress=progress,
        error_code=error_code,
        error_message=error_message,
        created_at=created_at,
        updated_at=created_at,
    )


def _client_with_session(session: Session) -> ASGITestClient:
    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    return ASGITestClient()


def test_meeting_list_is_empty(sqlite_engine: Engine) -> None:
    with Session(sqlite_engine, expire_on_commit=False) as session:
        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == []


def test_meeting_list_sorts_newest_first_and_uses_latest_job(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        older = _meeting(title="Older", created_at=now - timedelta(hours=1))
        newer = _meeting(title="Newer", created_at=now)
        old_job = _job(
            newer,
            created_at=now,
            status=ProcessingJobStatus.FAILED,
            stage="audio_preprocessing",
            progress=10,
            error_code="old_failure",
            error_message="An older attempt failed.",
        )
        latest_job = _job(
            newer,
            created_at=now + timedelta(minutes=1),
            status=ProcessingJobStatus.RUNNING,
            stage="speech_to_text",
            progress=55,
        )
        session.add_all([older, newer, old_job, latest_job])
        session.commit()

        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    body = response.json()
    assert response.status_code == 200
    assert [item["id"] for item in body] == [str(newer.id), str(older.id)]
    assert body[0]["current_stage"] == "speech_to_text"
    assert body[0]["progress"] == 55
    assert body[0]["error_code"] is None
    assert body[0]["error_message"] is None


def test_meeting_list_returns_running_job_state(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(title="Processing", created_at=now, status=MeetingStatus.PROCESSING)
        session.add(
            _job(
                meeting,
                created_at=now,
                status=ProcessingJobStatus.RUNNING,
                stage="transcript_merge",
                progress=92,
            )
        )
        session.commit()

        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    item = response.json()[0]
    assert item["status"] == "processing"
    assert item["current_stage"] == "transcript_merge"
    assert item["progress"] == 92
    assert item["processing_duration_seconds"] is None


def test_meeting_list_counts_completed_transcript_segments(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    completed_at = now + timedelta(minutes=5)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(title="Completed", created_at=now, status=MeetingStatus.COMPLETED)
        meeting.transcription_completed_at = completed_at
        meeting.updated_at = completed_at
        job = _job(
            meeting,
            created_at=now,
            status=ProcessingJobStatus.COMPLETED,
            stage="transcript_completed",
            progress=100,
        )
        segments = [
            TranscriptSegment(
                meeting=meeting,
                sequence_number=index,
                start_time=float(index),
                end_time=float(index + 1),
                text=f"Segment {index}",
                original_text=f"Segment {index}",
            )
            for index in range(3)
        ]
        session.add_all([meeting, job, *segments])
        session.commit()

        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    item = response.json()[0]
    assert item["segment_count"] == 3
    assert item["completed_at"] == completed_at.isoformat()
    assert item["processing_duration_seconds"] is None


def test_meeting_list_returns_safe_failure_details(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(title="Failed", created_at=now, status=MeetingStatus.FAILED)
        session.add(
            _job(
                meeting,
                created_at=now,
                status=ProcessingJobStatus.FAILED,
                stage="audio_preprocessing",
                progress=10,
                error_code="ffmpeg_conversion_failed",
                error_message="The audio file could not be converted.",
            )
        )
        session.commit()

        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    item = response.json()[0]
    assert item["error_code"] == "ffmpeg_conversion_failed"
    assert item["error_message"] == "The audio file could not be converted."
    assert "audio_path" not in item
    assert "processed_audio_path" not in item


def test_meeting_list_includes_meeting_without_job(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        meeting = _meeting(title=None, created_at=now)
        session.add(meeting)
        session.commit()

        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            app.dependency_overrides.clear()

    assert response.json() == [
        {
            "id": str(meeting.id),
            "title": None,
            "original_filename": "untitled.wav",
            "duration_seconds": 90.5,
            "status": "pending",
            "current_stage": None,
            "progress": None,
            "error_code": None,
            "error_message": None,
            "segment_count": 0,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "completed_at": None,
            "processing_duration_seconds": None,
            "archived_at": None,
        }
    ]


def test_meeting_list_hides_archived_by_default_and_can_include_it(
    sqlite_engine: Engine,
) -> None:
    now = datetime(2026, 7, 31, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        active = _meeting(title="Active", created_at=now)
        archived = _meeting(title="Archived", created_at=now - timedelta(minutes=1))
        archived.archived_at = now
        session.add_all([active, archived])
        session.commit()

        client = _client_with_session(session)
        try:
            default_response = client.get("/api/v1/meetings")
            inclusive_response = client.get("/api/v1/meetings?include_archived=true")
        finally:
            app.dependency_overrides.clear()

    assert [item["id"] for item in default_response.json()] == [str(active.id)]
    assert [item["id"] for item in inclusive_response.json()] == [
        str(active.id),
        str(archived.id),
    ]
    assert inclusive_response.json()[1]["archived_at"] == now.isoformat()


def test_meeting_list_uses_one_select_query(sqlite_engine: Engine) -> None:
    now = datetime(2026, 7, 29, 10, 0, 0)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        for index in range(4):
            meeting = _meeting(title=f"Meeting {index}", created_at=now + timedelta(minutes=index))
            job = _job(
                meeting,
                created_at=meeting.created_at,
                status=ProcessingJobStatus.PENDING,
                stage="queued",
                progress=0,
            )
            segment = TranscriptSegment(
                meeting=meeting,
                sequence_number=0,
                start_time=0,
                end_time=1,
                text="Transcript",
                original_text="Transcript",
            )
            session.add_all([meeting, job, segment])
        session.commit()

        select_count = 0

        def count_selects(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            nonlocal select_count
            if statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        event.listen(sqlite_engine, "before_cursor_execute", count_selects)
        client = _client_with_session(session)
        try:
            response = client.get("/api/v1/meetings")
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", count_selects)
            app.dependency_overrides.clear()

    assert response.status_code == 200
    assert len(response.json()) == 4
    assert select_count == 1
