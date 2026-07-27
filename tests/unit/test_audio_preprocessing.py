import json
import subprocess
from pathlib import Path

import pytest

from vietmeet.audio.preprocessing import (
    AudioPreprocessor,
    FFmpegConversionError,
    FFmpegUnavailableError,
    InvalidAudioMetadataError,
    InvalidProcessedAudioError,
    PreprocessingTimeoutError,
    SourceAudioMissingError,
    _parse_probe_output,
)


def probe_payload(**stream_overrides: object) -> bytes:
    stream = {
        "codec_type": "audio",
        "codec_name": "pcm_s16le",
        "sample_rate": "16000",
        "channels": 1,
        "duration": "1.25",
        "bit_rate": "256000",
        **stream_overrides,
    }
    return json.dumps(
        {
            "streams": [stream],
            "format": {
                "format_name": "wav",
                "duration": "1.25",
                "bit_rate": "256000",
            },
        }
    ).encode()


def preprocessor() -> AudioPreprocessor:
    return AudioPreprocessor("ffmpeg-test", "ffprobe-test", 12, 60.0)


def install_successful_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes | None = None,
) -> list[tuple[list[str], dict[str, object]]]:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        calls.append((command, kwargs))
        if command[0] == "ffmpeg-test":
            Path(command[-1]).write_bytes(b"canonical wav")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        return subprocess.CompletedProcess(command, 0, payload or probe_payload(), b"")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_preprocess_builds_secure_canonical_command_and_installs_verified_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source name.mp3"
    source.write_bytes(b"source")
    destination = tmp_path / "nested" / "server-id.wav"
    calls = install_successful_subprocess(monkeypatch)

    result = preprocessor().preprocess(source, destination)

    ffmpeg_command, kwargs = calls[0]
    assert ffmpeg_command == [
        "ffmpeg-test",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "mp3",
        "-i",
        str(source),
        "-map_metadata",
        "-1",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-y",
        str(destination.with_suffix(".processing.wav")),
    ]
    assert kwargs["shell"] is False
    assert kwargs["capture_output"] is True
    assert kwargs["timeout"] == 12
    assert destination.parent.is_dir()
    assert destination.read_bytes() == b"canonical wav"
    assert not destination.with_suffix(".processing.wav").exists()
    assert result.path == destination
    assert result.metadata.sample_rate == 16_000
    assert result.metadata.channels == 1
    assert calls[1][0] == [
        "ffprobe-test",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "wav",
        "-show_entries",
        (
            "format=format_name,duration,bit_rate:"
            "stream=codec_type,codec_name,sample_rate,channels,duration,bit_rate"
        ),
        "-of",
        "json",
        str(destination.with_suffix(".processing.wav")),
    ]


def test_missing_source_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SourceAudioMissingError):
        preprocessor().preprocess(tmp_path / "missing.wav", tmp_path / "output.wav")


def test_nonzero_ffmpeg_exit_removes_partial_and_preserves_existing_final(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    destination = tmp_path / "output.wav"
    destination.write_bytes(b"previous valid output")

    def fail(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        Path(command[-1]).write_bytes(b"partial")
        return subprocess.CompletedProcess(command, 1, b"", b"private/path: untrusted error")

    monkeypatch.setattr(subprocess, "run", fail)

    with pytest.raises(FFmpegConversionError) as error:
        preprocessor().preprocess(source, destination)

    assert str(error.value) == "The audio file could not be converted."
    assert "private" not in str(error.value)
    assert destination.read_bytes() == b"previous valid output"
    assert not destination.with_suffix(".processing.wav").exists()


def test_timeout_removes_partial_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    destination = tmp_path / "output.wav"

    def timeout(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        Path(command[-1]).write_bytes(b"partial")
        raise subprocess.TimeoutExpired(command, 12, stderr=b"internal details")

    monkeypatch.setattr(subprocess, "run", timeout)

    with pytest.raises(PreprocessingTimeoutError):
        preprocessor().preprocess(source, destination)

    assert not destination.exists()
    assert not destination.with_suffix(".processing.wav").exists()


def test_missing_ffmpeg_has_a_sanitized_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")

    def unavailable(*_: object, **__: object) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError("C:/secret/bin/ffmpeg")

    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(FFmpegUnavailableError) as error:
        preprocessor().preprocess(source, tmp_path / "output.wav")

    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    "stream_overrides",
    [
        {"sample_rate": "44100"},
        {"channels": 2},
        {"codec_name": "aac"},
    ],
)
def test_noncanonical_output_is_rejected_before_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stream_overrides: dict[str, object],
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    destination = tmp_path / "output.wav"
    install_successful_subprocess(monkeypatch, probe_payload(**stream_overrides))

    with pytest.raises(InvalidProcessedAudioError):
        preprocessor().preprocess(source, destination)

    assert not destination.exists()
    assert not destination.with_suffix(".processing.wav").exists()


def test_missing_audio_stream_is_rejected() -> None:
    payload = json.dumps({"streams": [], "format": {"format_name": "wav"}}).encode()
    with pytest.raises(InvalidAudioMetadataError):
        _parse_probe_output(payload, 60.0)


@pytest.mark.parametrize(
    ("field", "value"),
    [("sample_rate", "N/A"), ("channels", "invalid"), ("codec_name", "")],
)
def test_invalid_required_metadata_is_rejected(field: str, value: object) -> None:
    with pytest.raises(InvalidAudioMetadataError):
        _parse_probe_output(probe_payload(**{field: value}), 60.0)


@pytest.mark.parametrize("duration", ["0", "NaN", "Infinity", "-1", "invalid"])
def test_invalid_duration_is_rejected(duration: str) -> None:
    payload = json.loads(probe_payload())
    payload["format"]["duration"] = duration
    with pytest.raises(InvalidAudioMetadataError):
        _parse_probe_output(json.dumps(payload).encode(), 60.0)


@pytest.mark.parametrize("value", [None, "", "N/A"])
def test_optional_missing_bit_rate_is_safe(value: object) -> None:
    payload = json.loads(probe_payload())
    payload["format"]["bit_rate"] = value
    payload["streams"][0]["bit_rate"] = value

    metadata = _parse_probe_output(json.dumps(payload).encode(), 60.0)

    assert metadata.bit_rate is None


def test_duration_over_configured_maximum_is_rejected() -> None:
    payload = json.loads(probe_payload())
    payload["format"]["duration"] = "61"

    with pytest.raises(InvalidProcessedAudioError):
        _parse_probe_output(json.dumps(payload).encode(), 60.0)


def test_empty_output_is_rejected_and_not_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")

    def create_empty(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        Path(command[-1]).touch()
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", create_empty)
    destination = tmp_path / "output.wav"

    with pytest.raises(InvalidProcessedAudioError):
        preprocessor().preprocess(source, destination)

    assert not destination.exists()


def test_existing_output_is_regenerated_atomically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    destination = tmp_path / "output.wav"
    destination.write_bytes(b"old")
    install_successful_subprocess(monkeypatch)

    preprocessor().preprocess(source, destination)

    assert destination.read_bytes() == b"canonical wav"
