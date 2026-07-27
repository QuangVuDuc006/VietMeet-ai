import asyncio
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile, status

from vietmeet.api.core.errors import APIError

ALLOWED_EXTENSIONS = {".wav", ".mp3", ".m4a"}
FORMAT_NAMES = {
    ".wav": {"wav"},
    ".mp3": {"mp3"},
    ".m4a": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
}
FORCED_INPUT_FORMATS = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov"}
FFMPEG_PROTOCOL_ALLOWLIST = "file,pipe"
CHUNK_SIZE = 1024 * 1024
PROBE_TIMEOUT_SECONDS = 30
UNSAFE_FILENAME_CHARACTERS = re.compile(r"[^\w.() -]", flags=re.UNICODE)


@dataclass(frozen=True, slots=True)
class StoredAudio:
    absolute_path: Path
    relative_path: str
    original_filename: str
    duration_seconds: float | None


def sanitize_original_filename(filename: str | None) -> str:
    """Return a basename-only, display-safe filename for database metadata."""

    basename = (filename or "upload").replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    normalized = unicodedata.normalize("NFKC", basename)
    without_controls = "".join(character for character in normalized if character.isprintable())
    sanitized = UNSAFE_FILENAME_CHARACTERS.sub("_", without_controls)
    sanitized = re.sub(r"\s+", " ", sanitized).strip(" .")
    return (sanitized or "upload")[:512]


def _safe_destination(upload_directory: Path, extension: str) -> tuple[Path, Path]:
    try:
        upload_root = upload_directory.expanduser().resolve()
        upload_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "upload_storage_unavailable",
            "The upload storage is not available.",
        ) from exc

    destination = (upload_root / f"{uuid4()}{extension}").resolve()
    if not destination.is_relative_to(upload_root):
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "upload_storage_invalid",
            "The upload storage configuration is invalid.",
        )
    return upload_root, destination


async def _stream_to_disk(file: UploadFile, destination: Path, max_bytes: int) -> None:
    bytes_written = 0
    try:
        with destination.open("xb") as output:
            while chunk := await file.read(CHUNK_SIZE):
                bytes_written += len(chunk)
                if bytes_written > max_bytes:
                    raise APIError(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        "upload_too_large",
                        f"Audio uploads must not exceed {max_bytes} bytes.",
                    )
                output.write(chunk)
    except APIError:
        destination.unlink(missing_ok=True)
        raise
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "upload_write_failed",
            "The audio file could not be stored.",
        ) from exc
    except BaseException:
        destination.unlink(missing_ok=True)
        raise

    if bytes_written == 0:
        destination.unlink(missing_ok=True)
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            "empty_upload",
            "The uploaded audio file is empty.",
        )


async def _probe_audio(path: Path, extension: str, ffprobe_binary: str) -> float | None:
    command = (
        ffprobe_binary,
        "-v",
        "error",
        "-protocol_whitelist",
        FFMPEG_PROTOCOL_ALLOWLIST,
        "-f",
        FORCED_INPUT_FORMATS[extension],
        "-show_entries",
        "format=format_name,duration:stream=codec_type,codec_name:stream_disposition=attached_pic",
        "-of",
        "json",
        str(path),
    )
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (FileNotFoundError, PermissionError) as exc:
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "ffprobe_unavailable",
            "Audio validation is not configured correctly.",
        ) from exc

    try:
        stdout, _ = await asyncio.wait_for(
            process.communicate(),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            "malformed_audio",
            "The uploaded file could not be validated as audio.",
        ) from exc
    except BaseException:
        process.kill()
        await process.communicate()
        raise

    if process.returncode != 0:
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            "malformed_audio",
            "The uploaded file is not a valid audio file.",
        )

    try:
        probe = json.loads(stdout)
        format_data = probe["format"]
        format_names = set(format_data["format_name"].lower().split(","))
        audio_streams = [
            stream for stream in probe.get("streams", []) if stream.get("codec_type") == "audio"
        ]
        video_streams = [
            stream
            for stream in probe.get("streams", [])
            if stream.get("codec_type") == "video"
            and not stream.get("disposition", {}).get("attached_pic")
        ]
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            "malformed_audio",
            "The uploaded file could not be validated as audio.",
        ) from exc

    if not audio_streams or video_streams or format_names.isdisjoint(FORMAT_NAMES[extension]):
        raise APIError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported_audio_format",
            "Only valid WAV, MP3, and M4A audio files are supported.",
        )

    duration = format_data.get("duration")
    try:
        parsed_duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        return None
    if parsed_duration is None or not math.isfinite(parsed_duration) or parsed_duration <= 0:
        return None
    return parsed_duration


async def store_validated_audio(
    file: UploadFile,
    upload_directory: Path,
    max_bytes: int,
    ffprobe_binary: str,
) -> StoredAudio:
    original_filename = sanitize_original_filename(file.filename)
    extension = Path(original_filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise APIError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported_file_extension",
            "Only .wav, .mp3, and .m4a files are supported.",
        )

    upload_root, destination = _safe_destination(upload_directory, extension)
    await _stream_to_disk(file, destination, max_bytes)
    try:
        duration_seconds = await _probe_audio(destination, extension, ffprobe_binary)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise

    return StoredAudio(
        absolute_path=destination,
        relative_path=destination.relative_to(upload_root).as_posix(),
        original_filename=original_filename,
        duration_seconds=duration_seconds,
    )
