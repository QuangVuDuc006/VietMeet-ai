import asyncio
import io
import wave
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import av
import httpx
import pytest
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.core.config import Settings, get_settings
from apps.api.core.database import get_db
from apps.api.core.errors import APIError
from apps.api.main import app
from apps.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from services.audio import upload as audio_upload


class ASGITestClient:
    def post(self, url: str, **kwargs: object) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.post(url, **kwargs)

        return asyncio.run(request())


def make_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(bytes(1_600))
    return output.getvalue()


def make_encoded_audio(container_format: str, codec: str) -> bytes:
    output = io.BytesIO()
    container = av.open(output, mode="w", format=container_format)
    stream = container.add_stream(codec, rate=8_000)
    stream.layout = "mono"
    frame = av.AudioFrame(format="s16", layout="mono", samples=800)
    frame.sample_rate = 8_000
    frame.planes[0].update(bytes(frame.planes[0].buffer_size))
    for packet in stream.encode(frame):
        container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()
    return output.getvalue()


@pytest.fixture(scope="module")
def valid_audio() -> dict[str, bytes]:
    return {
        "wav": make_wav(),
        "mp3": make_encoded_audio("mp3", "mp3"),
        "m4a": make_encoded_audio("mp4", "aac"),
    }


@pytest.fixture
def upload_context(
    sqlite_engine: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[ASGITestClient, Session, Path], None, None]:
    session = Session(sqlite_engine, expire_on_commit=False)
    upload_directory = tmp_path / "private-uploads"
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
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
def test_valid_audio_upload_creates_file_and_database_records(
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

    assert response.status_code == status.HTTP_201_CREATED
    body = response.json()
    assert body["status"] == "pending"
    meeting = session.get(Meeting, UUID(body["meeting_id"]))
    job = session.get(ProcessingJob, UUID(body["job_id"]))
    assert meeting is not None
    assert job is not None
    assert meeting.title == "Weekly sync"
    assert meeting.original_filename == f"meeting.{extension}"
    assert meeting.language == "vi"
    assert meeting.status is MeetingStatus.PENDING
    assert meeting.duration_seconds == 0.1
    assert Path(meeting.audio_path).parent == Path(".")
    assert UUID(Path(meeting.audio_path).stem)
    assert Path(meeting.audio_path).suffix == f".{extension}"
    assert (upload_directory / meeting.audio_path).read_bytes() == valid_audio[extension]
    assert job.meeting_id == meeting.id
    assert job.status is ProcessingJobStatus.PENDING
    assert job.stage == "uploaded"
    assert job.progress == 0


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


@pytest.mark.parametrize("content", [b"not really audio", make_wav()[:20]])
def test_fake_or_malformed_audio_is_rejected_and_partial_file_is_removed(
    upload_context: tuple[ASGITestClient, Session, Path],
    monkeypatch: pytest.MonkeyPatch,
    content: bytes,
) -> None:
    client, session, upload_directory = upload_context

    async def reject_malformed(_: Path, __: str, ___: str) -> None:
        raise APIError(status.HTTP_400_BAD_REQUEST, "malformed_audio", "Invalid audio.")

    monkeypatch.setattr(audio_upload, "_probe_audio", reject_malformed)
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("fake.wav", content, "audio/wav")},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["error"]["code"] == "malformed_audio"
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_oversized_upload_is_rejected_while_streaming(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, upload_directory = upload_context
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
        MAX_UPLOAD_SIZE_BYTES=10,
        FFPROBE_BINARY="ffprobe-for-tests",
    )
    app.dependency_overrides[get_settings] = lambda: settings

    response = client.post(
        "/api/v1/meetings",
        files={"file": ("large.wav", b"0" * 11, "audio/wav")},
    )

    assert response.status_code == status.HTTP_413_CONTENT_TOO_LARGE
    assert response.json()["error"]["code"] == "upload_too_large"
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0


def test_path_traversal_filename_is_sanitized_and_never_used_for_storage(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
) -> None:
    client, session, upload_directory = upload_context

    response = client.post(
        "/api/v1/meetings",
        files={"file": ("../../dangerous<name>.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_201_CREATED
    meeting = session.get(Meeting, UUID(response.json()["meeting_id"]))
    assert meeting is not None
    assert meeting.original_filename == "dangerous_name_.wav"
    assert "dangerous" not in meeting.audio_path
    destination = (upload_directory / meeting.audio_path).resolve()
    assert destination.is_relative_to(upload_directory.resolve())
    assert destination.exists()


def test_database_failure_rolls_back_rows_and_removes_file(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context
    rollback = Mock(wraps=session.rollback)
    monkeypatch.setattr(session, "rollback", rollback)
    monkeypatch.setattr(session, "commit", Mock(side_effect=RuntimeError("database unavailable")))

    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_creation_failed"
    rollback.assert_called_once()
    assert not list(upload_directory.glob("*"))
    assert session.scalar(select(func.count()).select_from(Meeting)) == 0
    assert session.scalar(select(func.count()).select_from(ProcessingJob)) == 0
