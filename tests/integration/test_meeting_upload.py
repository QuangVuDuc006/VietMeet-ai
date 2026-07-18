import asyncio
import io
import wave
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.core.config import Settings, get_settings
from apps.api.core.database import get_db
from apps.api.core.errors import APIError
from apps.api.main import app
from apps.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from services.audio import preprocessing as audio_preprocessing
from services.audio import upload as audio_upload
from services.audio.preprocessing import (
    AudioMetadata,
    AudioPreprocessingError,
    PreprocessedAudio,
)
from services.stt import workflow as stt_workflow
from services.stt.dependencies import get_speech_to_text_service
from services.stt.whisper_service import (
    RuntimeConfiguration,
    TranscriptionInferenceError,
    TranscriptionResult,
    TranscriptPersistenceError,
    TranscriptSegmentResult,
)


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

    def get(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.get(url)

        return asyncio.run(request())


class FakeSpeechToTextService:
    model_size = "small"
    runtime = RuntimeConfiguration(device="cpu", compute_type="int8")

    def transcribe(self, _: Path, duration_seconds: float) -> TranscriptionResult:
        return TranscriptionResult(
            language="vi",
            language_probability=0.99,
            duration_seconds=duration_seconds,
            segments=[TranscriptSegmentResult(0, 0.0, duration_seconds, "Xin chào mọi người.")],
            inference_seconds=0.01,
        )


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
    return {
        "wav": make_wav(),
        "mp3": b"test mp3 bytes",
        "m4a": b"test m4a bytes",
    }


@pytest.fixture
def upload_context(
    sqlite_engine: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[ASGITestClient, Session, Path], None, None]:
    session = Session(sqlite_engine, expire_on_commit=False)
    upload_directory = tmp_path / "private-uploads"
    processed_directory = tmp_path / "private-processed"
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
        PROCESSED_AUDIO_DIR=processed_directory,
        MAX_UPLOAD_SIZE_BYTES=1024 * 1024,
        FFPROBE_BINARY="ffprobe-for-tests",
    )

    def override_db() -> Generator[Session, None, None]:
        yield session

    async def accept_valid_audio(_: Path, __: str, ___: str) -> float:
        return 0.1

    def preprocess(
        _: audio_preprocessing.AudioPreprocessor,
        __: Path,
        destination: Path,
    ) -> PreprocessedAudio:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"canonical wav")
        return PreprocessedAudio(
            destination,
            AudioMetadata(0.1, 16_000, 1, "pcm_s16le", "wav", 256_000),
        )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_speech_to_text_service] = FakeSpeechToTextService
    monkeypatch.setattr(audio_upload, "_probe_audio", accept_valid_audio)
    monkeypatch.setattr(audio_preprocessing.AudioPreprocessor, "preprocess", preprocess)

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
    assert body["status"] == "running"
    assert body["stage"] == "transcript_completed"
    assert body["progress"] == 70
    assert body["transcript_segment_count"] == 1
    assert body["audio"] == {
        "duration_seconds": 0.1,
        "sample_rate": 16000,
        "channels": 1,
        "codec": "pcm_s16le",
    }
    meeting = session.get(Meeting, UUID(body["meeting_id"]))
    job = session.get(ProcessingJob, UUID(body["job_id"]))
    assert meeting is not None
    assert job is not None
    assert meeting.title == "Weekly sync"
    assert meeting.original_filename == f"meeting.{extension}"
    assert meeting.language == "vi"
    assert meeting.status is MeetingStatus.PROCESSING
    assert meeting.duration_seconds == 0.1
    assert meeting.processed_audio_path == f"{meeting.id}.wav"
    assert meeting.audio_sample_rate == 16_000
    assert meeting.audio_channels == 1
    assert meeting.audio_codec == "pcm_s16le"
    assert Path(meeting.audio_path).parent == Path(".")
    assert UUID(Path(meeting.audio_path).stem)
    assert Path(meeting.audio_path).suffix == f".{extension}"
    assert (upload_directory / meeting.audio_path).read_bytes() == valid_audio[extension]
    assert job.meeting_id == meeting.id
    assert job.status is ProcessingJobStatus.RUNNING
    assert job.stage == "transcript_completed"
    assert job.progress == 70

    transcript_response = client.get(f"/api/v1/meetings/{meeting.id}/transcript")
    assert transcript_response.status_code == status.HTTP_200_OK
    assert transcript_response.json() == {
        "meeting_id": str(meeting.id),
        "language": "vi",
        "model": "small",
        "segments": [
            {
                "sequence_number": 0,
                "start_time": 0.0,
                "end_time": 0.1,
                "text": "Xin chào mọi người.",
            }
        ],
    }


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


def test_failed_preprocessing_marks_job_failed_and_preserves_original(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context

    def fail(*_: object, **__: object) -> PreprocessedAudio:
        raise AudioPreprocessingError

    monkeypatch.setattr(audio_preprocessing.AudioPreprocessor, "preprocess", fail)
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json() == {
        "error": {
            "code": "audio_preprocessing_failed",
            "message": "Audio preprocessing failed.",
        }
    }
    job = session.scalar(select(ProcessingJob))
    meeting = session.scalar(select(Meeting))
    assert job is not None
    assert meeting is not None
    assert job.status is ProcessingJobStatus.FAILED
    assert job.stage == "audio_preprocessing_failed"
    assert job.error_message == "Audio preprocessing failed."
    assert meeting.status is MeetingStatus.FAILED
    assert (upload_directory / meeting.audio_path).exists()


def test_metadata_commit_failure_does_not_return_success_or_leave_processed_file(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context
    real_commit = session.commit
    commit_count = 0

    def fail_second_commit() -> None:
        nonlocal commit_count
        commit_count += 1
        if commit_count == 2:
            raise RuntimeError("database unavailable")
        real_commit()

    monkeypatch.setattr(session, "commit", fail_second_commit)
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "audio_preprocessing_failed"
    meeting = session.scalar(select(Meeting))
    job = session.scalar(select(ProcessingJob))
    assert meeting is not None
    assert job is not None
    assert meeting.status is MeetingStatus.FAILED
    assert job.status is ProcessingJobStatus.FAILED
    assert (upload_directory / meeting.audio_path).exists()
    assert not list((upload_directory.parent / "private-processed").glob("*.wav"))


def test_unknown_meeting_transcript_returns_404(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, _, _ = upload_context
    response = client.get("/api/v1/meetings/00000000-0000-0000-0000-000000000000/transcript")
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["error"]["code"] == "meeting_not_found"


def test_transcript_not_ready_returns_conflict(
    upload_context: tuple[ASGITestClient, Session, Path],
) -> None:
    client, session, _ = upload_context
    meeting = Meeting(original_filename="pending.wav", audio_path="pending.wav")
    session.add(meeting)
    session.commit()

    response = client.get(f"/api/v1/meetings/{meeting.id}/transcript")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["error"]["code"] == "transcript_not_ready"


def test_failed_inference_marks_job_failed_and_preserves_audio(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
) -> None:
    client, session, upload_directory = upload_context

    class FailingSpeechToTextService(FakeSpeechToTextService):
        def transcribe(self, _: Path, duration_seconds: float) -> TranscriptionResult:
            raise TranscriptionInferenceError from RuntimeError("private model path")

    app.dependency_overrides[get_speech_to_text_service] = FailingSpeechToTextService
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json() == {
        "error": {
            "code": "speech_to_text_failed",
            "message": "Speech-to-text processing failed.",
        }
    }
    assert "private" not in response.text
    meeting = session.scalar(select(Meeting))
    job = session.scalar(select(ProcessingJob))
    assert meeting is not None
    assert job is not None
    assert meeting.status is MeetingStatus.FAILED
    assert job.status is ProcessingJobStatus.FAILED
    assert job.stage == "speech_to_text"
    assert job.error_message == (
        "transcription_inference_failed: Speech-to-text processing failed."
    )
    assert (upload_directory / meeting.audio_path).exists()
    assert (upload_directory.parent / "private-processed" / meeting.processed_audio_path).exists()


def test_segment_persistence_failure_rolls_back_partial_transcript(
    upload_context: tuple[ASGITestClient, Session, Path],
    valid_audio: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory = upload_context

    def fail_after_flush(
        db: Session,
        *,
        meeting: Meeting,
        **_: object,
    ) -> int:
        db.add(
            TranscriptSegment(
                meeting_id=meeting.id,
                sequence_number=0,
                start_time=0.0,
                end_time=0.1,
                text="partial",
            )
        )
        db.flush()
        raise TranscriptPersistenceError

    monkeypatch.setattr(stt_workflow, "replace_transcript", fail_after_flush)
    response = client.post(
        "/api/v1/meetings",
        files={"file": ("meeting.wav", valid_audio["wav"], "audio/wav")},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert session.scalar(select(func.count()).select_from(TranscriptSegment)) == 0
    meeting = session.scalar(select(Meeting))
    job = session.scalar(select(ProcessingJob))
    assert meeting is not None
    assert job is not None
    assert job.status is ProcessingJobStatus.FAILED
    assert job.stage == "speech_to_text"
    assert (upload_directory / meeting.audio_path).exists()
    assert (upload_directory.parent / "private-processed" / meeting.processed_audio_path).exists()
