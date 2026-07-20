import json
import logging
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CANONICAL_SAMPLE_RATE = 16_000
CANONICAL_CHANNELS = 1
CANONICAL_CODEC_NAMES = {"pcm_s16le", "pcm_s16le_planar"}
FFMPEG_PROTOCOL_ALLOWLIST = "file,pipe"
SOURCE_INPUT_FORMATS = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov"}


class AudioPreprocessingError(Exception):
    """Base class for failures with a safe message suitable for persistence."""

    category = "audio_preprocessing_error"
    safe_message = "Audio preprocessing failed."

    def __str__(self) -> str:
        return self.safe_message


class SourceAudioMissingError(AudioPreprocessingError):
    category = "source_audio_missing"
    safe_message = "The stored source audio is unavailable."


class FFmpegUnavailableError(AudioPreprocessingError):
    category = "ffmpeg_unavailable"
    safe_message = "Audio preprocessing is not configured correctly."


class FFprobeUnavailableError(AudioPreprocessingError):
    category = "ffprobe_unavailable"
    safe_message = "Audio verification is not configured correctly."


class PreprocessingTimeoutError(AudioPreprocessingError):
    category = "audio_preprocessing_timeout"
    safe_message = "Audio preprocessing timed out."


class FFmpegConversionError(AudioPreprocessingError):
    category = "ffmpeg_conversion_failed"
    safe_message = "The audio file could not be converted."


class InvalidProcessedAudioError(AudioPreprocessingError):
    category = "invalid_processed_audio"
    safe_message = "The converted audio did not pass verification."


class InvalidAudioMetadataError(InvalidProcessedAudioError):
    category = "invalid_audio_metadata"
    safe_message = "The converted audio metadata is invalid."


class AudioStorageError(AudioPreprocessingError):
    category = "audio_storage_failure"
    safe_message = "Processed audio storage is unavailable."


@dataclass(frozen=True, slots=True)
class AudioMetadata:
    duration_seconds: float
    sample_rate: int
    channels: int
    codec_name: str
    format_name: str
    bit_rate: int | None = None


@dataclass(frozen=True, slots=True)
class PreprocessedAudio:
    path: Path
    metadata: AudioMetadata


def _required_string(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidAudioMetadataError
    parsed = value.strip()
    if not parsed or parsed.upper() == "N/A":
        raise InvalidAudioMetadataError
    return parsed


def _positive_int(value: object) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        parsed = int(_required_string(value) if isinstance(value, str) else value)
    except (TypeError, ValueError, InvalidAudioMetadataError) as exc:
        raise InvalidAudioMetadataError from exc
    if parsed <= 0:
        raise InvalidAudioMetadataError
    return parsed


def _positive_float(value: object) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        parsed = float(_required_string(value) if isinstance(value, str) else value)
    except (TypeError, ValueError, InvalidAudioMetadataError) as exc:
        raise InvalidAudioMetadataError from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise InvalidAudioMetadataError
    return parsed


def _optional_bit_rate(*values: object) -> int | None:
    for value in values:
        if value is None or (isinstance(value, str) and value.strip().upper() in {"", "N/A"}):
            continue
        return _positive_int(value)
    return None


def _parse_probe_output(payload: bytes, max_duration_seconds: float) -> AudioMetadata:
    try:
        probe: Any = json.loads(payload)
        streams = probe.get("streams", [])
        format_data = probe["format"]
        audio_stream = next(stream for stream in streams if stream.get("codec_type") == "audio")
        codec_name = _required_string(audio_stream.get("codec_name")).lower()
        format_name = _required_string(format_data.get("format_name")).lower()
        sample_rate = _positive_int(audio_stream.get("sample_rate"))
        channels = _positive_int(audio_stream.get("channels"))
        duration_value = format_data.get("duration")
        if duration_value is None or (
            isinstance(duration_value, str) and duration_value.strip().upper() in {"", "N/A"}
        ):
            duration_value = audio_stream.get("duration")
        duration_seconds = _positive_float(duration_value)
        bit_rate = _optional_bit_rate(
            format_data.get("bit_rate"),
            audio_stream.get("bit_rate"),
        )
    except (json.JSONDecodeError, KeyError, StopIteration, TypeError, AttributeError) as exc:
        raise InvalidAudioMetadataError from exc

    if duration_seconds > max_duration_seconds:
        raise InvalidProcessedAudioError
    if sample_rate != CANONICAL_SAMPLE_RATE or channels != CANONICAL_CHANNELS:
        raise InvalidProcessedAudioError
    if codec_name not in CANONICAL_CODEC_NAMES:
        raise InvalidProcessedAudioError
    if "wav" not in {name.strip() for name in format_name.split(",")}:
        raise InvalidProcessedAudioError

    return AudioMetadata(
        duration_seconds=duration_seconds,
        sample_rate=sample_rate,
        channels=channels,
        codec_name=codec_name,
        format_name=format_name,
        bit_rate=bit_rate,
    )


@dataclass(frozen=True, slots=True)
class AudioPreprocessor:
    ffmpeg_binary: str
    ffprobe_binary: str
    timeout_seconds: int
    max_duration_seconds: float

    def _verify(self, path: Path) -> AudioMetadata:
        try:
            if not path.is_file() or path.stat().st_size <= 0:
                raise InvalidProcessedAudioError
        except OSError as exc:
            raise AudioStorageError from exc

        command = [
            self.ffprobe_binary,
            "-v",
            "error",
            "-protocol_whitelist",
            FFMPEG_PROTOCOL_ALLOWLIST,
            "-f",
            "wav",
            "-show_entries",
            (
                "format=format_name,duration,bit_rate:"
                "stream=codec_type,codec_name,sample_rate,channels,duration,bit_rate"
            ),
            "-of",
            "json",
            str(path),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                check=False,
                shell=False,
                timeout=self.timeout_seconds,
            )
        except (FileNotFoundError, PermissionError) as exc:
            raise FFprobeUnavailableError from exc
        except subprocess.TimeoutExpired as exc:
            raise PreprocessingTimeoutError from exc
        except OSError as exc:
            raise AudioStorageError from exc

        if result.returncode != 0:
            logger.warning(
                "Processed audio verification failed returncode=%s stderr_bytes=%s",
                result.returncode,
                len(result.stderr),
            )
            raise InvalidProcessedAudioError
        return _parse_probe_output(result.stdout, self.max_duration_seconds)

    def preprocess(self, source_path: Path, destination_path: Path) -> PreprocessedAudio:
        """Regenerate one canonical WAV and install it only after successful verification."""

        if not source_path.is_file():
            raise SourceAudioMissingError
        source_format = SOURCE_INPUT_FORMATS.get(source_path.suffix.lower())
        if source_format is None:
            raise FFmpegConversionError
        temporary_path = destination_path.with_suffix(".processing.wav")
        try:
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path.unlink(missing_ok=True)
        except OSError as exc:
            raise AudioStorageError from exc

        command = [
            self.ffmpeg_binary,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            FFMPEG_PROTOCOL_ALLOWLIST,
            "-f",
            source_format,
            "-i",
            str(source_path),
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
            str(temporary_path),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                check=False,
                shell=False,
                timeout=self.timeout_seconds,
            )
            if result.returncode != 0:
                logger.warning(
                    "FFmpeg conversion failed returncode=%s stderr_bytes=%s",
                    result.returncode,
                    len(result.stderr),
                )
                raise FFmpegConversionError
            metadata = self._verify(temporary_path)
            temporary_path.replace(destination_path)
            return PreprocessedAudio(path=destination_path, metadata=metadata)
        except (FileNotFoundError, PermissionError) as exc:
            raise FFmpegUnavailableError from exc
        except subprocess.TimeoutExpired as exc:
            raise PreprocessingTimeoutError from exc
        except AudioPreprocessingError:
            raise
        except OSError as exc:
            raise AudioStorageError from exc
        finally:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Failed to remove a temporary processed audio file")
