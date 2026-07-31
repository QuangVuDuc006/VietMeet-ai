import asyncio
import io
import wave
from collections.abc import Generator
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import status
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
)
from vietmeet.api.models.common import utc_now
from vietmeet.audio import preprocessing as audio_preprocessing
from vietmeet.audio import upload as audio_upload
from vietmeet.stt.dependencies import get_speech_to_text_service


class ASGITestClient:
    def request(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(send())

    def post(self, url: str, **kwargs: object) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def get(self, url: str, **kwargs: object) -> httpx.Response:
        return self.request("GET", url, **kwargs)


def make_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(bytes(1_600))
    return output.getvalue()


@pytest.fixture
def async_api_context(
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

    def preprocessing_must_not_run(*_: object, **__: object) -> None:
        raise AssertionError("preprocessing ran inside POST /meetings")

    def stt_must_not_resolve() -> None:
        raise AssertionError("STT dependency resolved inside POST /meetings")

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_speech_to_text_service] = stt_must_not_resolve
    monkeypatch.setattr(audio_upload, "_probe_audio", accept_valid_audio)
    monkeypatch.setattr(
        audio_preprocessing.AudioPreprocessor,
        "preprocess",
        preprocessing_must_not_run,
    )

    yield ASGITestClient(), session, upload_directory

    app.dependency_overrides.clear()
    session.close()


def test_upload_returns_202_queued_before_preprocessing_or_stt(
    async_api_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, upload_directory = async_api_context

    response = client.post(
        "/api/v1/meetings",
        data={"title": "Weekly sync"},
        files={"file": ("meeting.wav", make_wav(), "audio/wav")},
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    body = response.json()
    assert set(body) == {"meeting_id", "job_id", "status", "stage", "progress"}
    assert body["status"] == "pending"
    assert body["stage"] == "queued"
    assert body["progress"] == 0
    assert response.headers["location"] == f"/api/v1/jobs/{body['job_id']}"
    assert response.headers["cache-control"] == "no-store"
    meeting = session.get(Meeting, UUID(body["meeting_id"]))
    job = session.get(ProcessingJob, UUID(body["job_id"]))
    assert meeting is not None and job is not None
    assert meeting.status is MeetingStatus.PENDING
    assert job.status is ProcessingJobStatus.PENDING
    assert job.stage == "queued"
    assert job.progress == 0
    assert (upload_directory / meeting.audio_path).is_file()


@pytest.mark.parametrize(
    ("job_status", "stage", "progress", "error_code", "error_message", "retry_after"),
    [
        (ProcessingJobStatus.PENDING, "queued", 0, None, None, "1"),
        (ProcessingJobStatus.RUNNING, "speech_to_text", 55, None, None, "1"),
        (ProcessingJobStatus.COMPLETED, "transcript_completed", 100, None, None, None),
        (
            ProcessingJobStatus.FAILED,
            "audio_preprocessing",
            10,
            "ffmpeg_conversion_failed",
            "The audio file could not be converted.",
            None,
        ),
    ],
)
def test_job_status_contract_and_polling_headers(
    async_api_context: tuple[ASGITestClient, Session, Path],
    job_status: ProcessingJobStatus,
    stage: str,
    progress: int,
    error_code: str | None,
    error_message: str | None,
    retry_after: str | None,
) -> None:
    client, session, _ = async_api_context
    meeting = Meeting(original_filename="meeting.wav", audio_path="meeting.wav")
    job = ProcessingJob(
        meeting=meeting,
        status=job_status,
        stage=stage,
        progress=progress,
        error_code=error_code,
        error_message=error_message,
    )
    session.add_all([meeting, job])
    session.commit()

    response = client.get(f"/api/v1/jobs/{job.id}")

    assert response.status_code == status.HTTP_200_OK
    assert response.headers["cache-control"] == "no-store"
    assert response.headers.get("retry-after") == retry_after
    assert response.json() == {
        "job_id": str(job.id),
        "meeting_id": str(meeting.id),
        "status": job_status.value,
        "stage": stage,
        "progress": progress,
        "error": (
            {"code": error_code, "message": error_message} if error_code is not None else None
        ),
    }


def test_unknown_job_returns_existing_error_envelope(
    async_api_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, _, _ = async_api_context

    response = client.get(f"/api/v1/jobs/{uuid4()}")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {
        "error": {"code": "job_not_found", "message": "The processing job was not found."}
    }


@pytest.mark.parametrize(
    ("meeting_status", "job_status", "stage", "expected_code"),
    [
        (
            MeetingStatus.PENDING,
            ProcessingJobStatus.PENDING,
            "queued",
            "transcript_not_ready",
        ),
        (
            MeetingStatus.PROCESSING,
            ProcessingJobStatus.RUNNING,
            "speech_to_text",
            "transcript_not_ready",
        ),
        (
            MeetingStatus.FAILED,
            ProcessingJobStatus.FAILED,
            "speech_to_text",
            "transcript_unavailable",
        ),
    ],
)
def test_transcript_readiness_tracks_terminal_job_state(
    async_api_context: tuple[ASGITestClient, Session, Path],
    meeting_status: MeetingStatus,
    job_status: ProcessingJobStatus,
    stage: str,
    expected_code: str,
) -> None:
    client, session, _ = async_api_context
    meeting = Meeting(
        original_filename="meeting.wav",
        audio_path="meeting.wav",
        status=meeting_status,
    )
    job = ProcessingJob(meeting=meeting, status=job_status, stage=stage, progress=10)
    session.add_all([meeting, job])
    session.commit()

    response = client.get(f"/api/v1/meetings/{meeting.id}/transcript")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["error"]["code"] == expected_code


def test_terminal_no_speech_returns_empty_transcript(
    async_api_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, _ = async_api_context
    meeting = Meeting(
        original_filename="meeting.wav",
        audio_path="meeting.wav",
        status=MeetingStatus.COMPLETED,
        transcription_model="small",
        transcription_completed_at=utc_now(),
    )
    job = ProcessingJob(
        meeting=meeting,
        status=ProcessingJobStatus.COMPLETED,
        stage="no_speech",
        progress=100,
    )
    session.add_all([meeting, job])
    session.commit()

    response = client.get(f"/api/v1/meetings/{meeting.id}/transcript")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "meeting_id": str(meeting.id),
        "language": "vi",
        "model": "small",
        "segments": [],
    }


@pytest.mark.parametrize(
    ("origin", "expected_allow_origin"),
    [
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://127.0.0.1:5173", "http://127.0.0.1:5173"),
        ("https://public.example", None),
    ],
)
def test_cors_uses_explicit_local_vite_allowlist(
    origin: str,
    expected_allow_origin: str | None,
) -> None:
    response = ASGITestClient().request(
        "OPTIONS",
        "/api/v1/meetings",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.headers.get("access-control-allow-origin") == expected_allow_origin
    if expected_allow_origin is not None:
        assert (
            response.headers["access-control-allow-methods"] == "DELETE, GET, PATCH, POST, OPTIONS"
        )
        assert response.headers.get("access-control-allow-credentials") != "true"
