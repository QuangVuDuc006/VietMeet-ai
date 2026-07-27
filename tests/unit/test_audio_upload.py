import asyncio
import json
from pathlib import Path

import pytest
from fastapi import status

from vietmeet.api.core.errors import APIError
from vietmeet.audio import upload


class FakeProcess:
    def __init__(self, payload: dict[str, object], returncode: int = 0) -> None:
        self.returncode = returncode
        self.payload = json.dumps(payload).encode()

    async def communicate(self) -> tuple[bytes, bytes]:
        return self.payload, b"probe error"

    def kill(self) -> None:
        self.returncode = -1


@pytest.mark.parametrize(
    ("extension", "format_name"),
    [(".wav", "wav"), (".mp3", "mp3"), (".m4a", "mov,mp4,m4a,3gp,3g2,mj2")],
)
def test_probe_accepts_supported_container_with_audio_stream(
    monkeypatch: pytest.MonkeyPatch,
    extension: str,
    format_name: str,
) -> None:
    commands: list[tuple[object, ...]] = []
    process = FakeProcess(
        {
            "streams": [{"codec_type": "audio", "codec_name": "aac"}],
            "format": {"format_name": format_name, "duration": "1.25"},
        }
    )

    async def create_process(*command: object, **__: object) -> FakeProcess:
        commands.append(command)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)

    duration = asyncio.run(upload._probe_audio(Path("audio"), extension, "ffprobe"))

    assert duration == 1.25
    forced_format = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov"}[extension]
    assert commands == [
        (
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            forced_format,
            "-show_entries",
            (
                "format=format_name,duration:"
                "stream=codec_type,codec_name:"
                "stream_disposition=attached_pic"
            ),
            "-of",
            "json",
            "audio",
        )
    ]


def test_probe_rejects_valid_but_unsupported_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = FakeProcess(
        {
            "streams": [{"codec_type": "audio", "codec_name": "vorbis"}],
            "format": {"format_name": "ogg", "duration": "1.0"},
        }
    )

    async def create_process(*_: object, **__: object) -> FakeProcess:
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)

    with pytest.raises(APIError) as error:
        asyncio.run(upload._probe_audio(Path("audio.wav"), ".wav", "ffprobe"))

    assert error.value.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE


def test_probe_reports_missing_ffprobe_as_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(APIError) as error:
        asyncio.run(
            upload._probe_audio(
                tmp_path / "audio.wav",
                ".wav",
                str(tmp_path / "missing-ffprobe"),
            )
        )

    assert error.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert error.value.code == "ffprobe_unavailable"


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("../../meeting.wav", "meeting.wav"),
        ("..\\..\\meeting.wav", "meeting.wav"),
        ("team<script>.m4a", "team_script_.m4a"),
        ("\x00\x01.wav", "wav"),
    ],
)
def test_original_filename_sanitization(filename: str, expected: str) -> None:
    assert upload.sanitize_original_filename(filename) == expected
