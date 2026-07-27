import asyncio
import io
import wave
from collections.abc import Generator
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.core.errors import APIError
from vietmeet.api.main import app
from vietmeet.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from vietmeet.audio import upload as audio_upload


class ASGITestClient:
    def post(self, url: str, **kwargs: object) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                return await client.post(url, **kwargs)

        return asyncio.run(request())

    def get(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                return await client.get(url)

        return asyncio.run(request())


def make_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(bytes(1_600))
    return output.getvalue()


@pytest.fixture(scope="module")
def valid_audio() -> dict[str, bytes]:
    return {"wav": make_wav(), "mp3": b"test mp3 bytes", "m4a": b"test m4a bytes"}


@pytest.fixture
def upload_context(
    sqlite_engine: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[ASGITestClient, Session, Path], None, None]:
    session = Session(sqlite_engine, expire_on_commit=False)  # type: ignore[arg-type]
    upload_directory = tmp_path / "private-uploads"
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
        PROCESSED_AUDIO_DIR=tmp_path / "private-processed",
        MAX_UPLOAD_SIZE_BYTES=1024 * 1024,
        FFPROBE_BINARY="ffprobe-for-tests",
    )

    def override_db() -> Generator[Session, None, None]:
        yield session

    async def accept_valid_audio(_: Path, __: str, ___: str) -> float:
        return 0.1

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(audio_upload, "_probe_audio", accept_valid_audio)
    yield ASGITestClient(), session, upload_directory
    app.dependency_overrides.clear()
    session.close()


@pytest.mark.parametrize("extension", ["wav", "mp3", "m4a"])
def test_valid_audio_upload_enqueues_private_file(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    extension: str,
) -> None:
    client, session, upload_directory = upload_context

    response = client.post(
        "/api/v1/meetings",
        data={"title": "Weekly sync"},
        files={"file": (f"meeting.{extension}", valid_audio[extension], "text/plain")},
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    body = response.json()
    meeting = session.get(Meeting, UUID(body["meeting_id"]))
    job = session.get(ProcessingJob, UUID(body["job_id"]))
    assert meeting is not None and job is not None
    assert meeting.status is MeetingStatus.PENDING
    assert meeting.title == "Weekly sync"
    assert meeting.duration_seconds == 0.1
    assert job.status is ProcessingJobStatus.PENDING
    assert (upload_directory / meeting.audio_path).read_bytes() == valid_audio[extension]


def test_empty_upload_is_rejected_and_cleaned_up(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, upload_directory = upload_context
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("empty.wav", b"", "audio/wav")},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["error"]["code"] == "empty_upload"
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_cross_origin_browser_upload_is_rejected_before_storage(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
) -> None:
    client, session, upload_directory = upload_context

    response = client.post(
        "/api/v1/meetings",
        headers={"Origin": "https://attacker.example"},
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json()["error"]["code"] == "origin_not_allowed"
    assert not upload_directory.exists()
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_compose_browser_origin_can_upload(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
) -> None:
    client, session, _ = upload_context

    response = client.post(
        "/api/v1/meetings",
        headers={"Origin": "http://localhost:3000"},
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert session.scalar(select(func.count()).select_from(Meeting)) == 1


def test_unsupported_extension_is_rejected(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, _, upload_directory = upload_context
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("notes.txt", b"not audio", "audio/wav")},
    )
    assert response.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    assert response.json()["error"]["code"] == "unsupported_file_extension"
    assert not upload_directory.exists()


def test_malformed_audio_is_rejected_and_partial_file_is_removed(
    upload_context: tuple[ASGITestClient, Session, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context

    async def reject_malformed(_: Path, __: str, ___: str) -> None:
        raise APIError(status.HTTP_400_BAD_REQUEST, "malformed_audio", "Invalid audio.")

    monkeypatch.setattr(audio_upload, "_probe_audio", reject_malformed)
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("fake.wav", b"not audio", "audio/wav")},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_oversized_upload_is_rejected_while_streaming_and_cleaned(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, upload_directory = upload_context
    app.dependency_overrides[get_settings] = lambda: Settings(
        UPLOAD_DIRECTORY=upload_directory,
        MAX_UPLOAD_SIZE_BYTES=10,
        FFPROBE_BINARY="ffprobe-for-tests",
    )

    response = client.post(
        "/api/v1/meetings",
        files={"file": ("large.wav", b"0" * 11, "audio/wav")},
    )

    assert response.status_code == status.HTTP_413_CONTENT_TOO_LARGE
    assert response.json()["error"]["code"] == "upload_too_large"
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_hostile_filename_is_display_sanitized_and_storage_is_isolated(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
) -> None:
    client, session, upload_directory = upload_context

    response = client.post(
        "/api/v1/meetings",
        files={
            "file": (
                "../../dangerous<name>.wav",
                valid_audio["wav"],
                "audio/wav",
            )
        },
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    meeting = session.get(Meeting, UUID(response.json()["meeting_id"]))
    assert meeting is not None
    assert meeting.original_filename == "dangerous_name_.wav"
    assert "dangerous" not in meeting.audio_path
    stored_path = (upload_directory / meeting.audio_path).resolve()
    assert stored_path.is_relative_to(upload_directory.resolve())
    assert stored_path.is_file()


def test_database_failure_removes_stored_upload(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context
    monkeypatch.setattr(session, "commit", Mock(side_effect=RuntimeError("database unavailable")))
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )
    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_creation_failed"
    assert not list(upload_directory.glob("*"))


def test_unknown_meeting_transcript_returns_404(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, _, _ = upload_context
    response = client.get("/api/v1/meetings/00000000-0000-0000-0000-000000000000/transcript")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["error"]["code"] == "meeting_not_found"
