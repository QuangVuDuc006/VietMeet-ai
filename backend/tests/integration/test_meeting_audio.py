import asyncio
from collections.abc import Generator, Iterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import Meeting, MeetingStatus
from vietmeet.api.routes import meetings as meeting_routes


class ASGITestClient:
    def get(self, url: str, **kwargs: object) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.get(url, **kwargs)

        return asyncio.run(request())


@pytest.fixture
def audio_api_context(
    sqlite_engine: Engine,
    tmp_path: Path,
) -> Generator[tuple[ASGITestClient, Session, Path, Path], None, None]:
    session = Session(sqlite_engine, expire_on_commit=False)
    upload_directory = tmp_path / "uploads"
    processed_directory = tmp_path / "processed"
    upload_directory.mkdir()
    processed_directory.mkdir()
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
        PROCESSED_AUDIO_DIR=processed_directory,
    )

    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    yield ASGITestClient(), session, upload_directory, processed_directory
    app.dependency_overrides.clear()
    session.close()


def _create_meeting(
    session: Session,
    *,
    audio_path: str = "original.mp3",
    processed_audio_path: str | None = None,
) -> Meeting:
    meeting = Meeting(
        original_filename="recording.mp3",
        audio_path=audio_path,
        processed_audio_path=processed_audio_path,
        duration_seconds=12.5,
        status=MeetingStatus.COMPLETED,
    )
    session.add(meeting)
    session.commit()
    return meeting


def test_audio_returns_404_when_meeting_does_not_exist(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, _, _, _ = audio_api_context

    response = client.get(f"/api/v1/meetings/{uuid4()}/audio")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "meeting_not_found"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_audio_returns_404_when_stored_file_does_not_exist(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    meeting = _create_meeting(session, audio_path="missing.mp3")

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "meeting_audio_not_found"
    assert str(upload_directory.resolve()) not in response.text


def test_audio_full_response_prefers_processed_wav(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = audio_api_context
    original = b"original-audio"
    processed = b"RIFF-processed-audio"
    (upload_directory / "original.mp3").write_bytes(original)
    (processed_directory / "normalized.wav").write_bytes(processed)
    meeting = _create_meeting(
        session,
        processed_audio_path="normalized.wav",
    )

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 200
    assert response.content == processed
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == str(len(processed))
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-range" not in response.headers


def test_audio_falls_back_to_original_when_processed_audio_is_unavailable(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    original = b"fallback-mp3"
    (upload_directory / "original.mp3").write_bytes(original)
    meeting = _create_meeting(
        session,
        processed_audio_path="missing.wav",
    )

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 200
    assert response.content == original
    assert response.headers["content-type"] == "audio/mpeg"


def test_audio_returns_bounded_range(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    content = b"0123456789"
    (upload_directory / "original.mp3").write_bytes(content)
    meeting = _create_meeting(session)

    response = client.get(
        f"/api/v1/meetings/{meeting.id}/audio",
        headers={"Range": "bytes=2-5"},
    )

    assert response.status_code == 206
    assert response.content == b"2345"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == "4"
    assert response.headers["content-range"] == "bytes 2-5/10"


def test_audio_returns_open_ended_range(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    (upload_directory / "original.mp3").write_bytes(b"0123456789")
    meeting = _create_meeting(session)

    response = client.get(
        f"/api/v1/meetings/{meeting.id}/audio",
        headers={"Range": "bytes=6-"},
    )

    assert response.status_code == 206
    assert response.content == b"6789"
    assert response.headers["content-length"] == "4"
    assert response.headers["content-range"] == "bytes 6-9/10"


def test_audio_returns_suffix_range(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    (upload_directory / "original.mp3").write_bytes(b"0123456789")
    meeting = _create_meeting(session)

    response = client.get(
        f"/api/v1/meetings/{meeting.id}/audio",
        headers={"Range": "bytes=-3"},
    )

    assert response.status_code == 206
    assert response.content == b"789"
    assert response.headers["content-range"] == "bytes 7-9/10"


@pytest.mark.parametrize(
    "range_header",
    [
        "bytes=10-",
        "bytes=6-2",
        "bytes=-0",
        "bytes=0-1,4-5",
        "items=0-1",
        "bytes=invalid",
    ],
)
def test_audio_returns_416_for_invalid_or_unsatisfiable_range(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
    range_header: str,
) -> None:
    client, session, upload_directory, _ = audio_api_context
    (upload_directory / "original.mp3").write_bytes(b"0123456789")
    meeting = _create_meeting(session)

    response = client.get(
        f"/api/v1/meetings/{meeting.id}/audio",
        headers={"Range": range_header},
    )

    assert response.status_code == 416
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-range"] == "bytes */10"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json()["error"]["code"] == "invalid_audio_range"


def test_audio_rejects_path_traversal_without_leaking_absolute_path(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, _, _ = audio_api_context
    outside_file = tmp_path / "outside.mp3"
    outside_file.write_bytes(b"private")
    meeting = _create_meeting(session, audio_path="../outside.mp3")

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "meeting_audio_not_found"
    assert str(outside_file.resolve()) not in response.text
    assert "outside.mp3" not in response.text


def test_audio_does_not_serve_directories(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = audio_api_context
    (upload_directory / "recording.mp3").mkdir()
    meeting = _create_meeting(session, audio_path="recording.mp3")

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 404


def test_audio_response_is_read_in_bounded_chunks(
    audio_api_context: tuple[ASGITestClient, Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory, _ = audio_api_context
    content = bytes(range(100))
    (upload_directory / "original.mp3").write_bytes(content)
    meeting = _create_meeting(session)
    chunk_lengths: list[int] = []
    original_iterator = meeting_routes.iter_audio_bytes

    def tracking_iterator(*args: object, **kwargs: object) -> Iterator[bytes]:
        kwargs["chunk_size"] = 16
        for chunk in original_iterator(*args, **kwargs):  # type: ignore[arg-type]
            chunk_lengths.append(len(chunk))
            yield chunk

    monkeypatch.setattr(meeting_routes, "iter_audio_bytes", tracking_iterator)

    response = client.get(f"/api/v1/meetings/{meeting.id}/audio")

    assert response.status_code == 200
    assert response.content == content
    assert len(chunk_lengths) > 1
    assert max(chunk_lengths) <= 16
