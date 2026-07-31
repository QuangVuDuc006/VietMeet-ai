"""Safe filesystem and byte-range helpers for meeting audio responses."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO

AUDIO_STREAM_CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True, slots=True)
class StoredAudioFile:
    path: Path
    media_type: str


@dataclass(frozen=True, slots=True)
class ByteRange:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


class InvalidRangeError(ValueError):
    """Raised when a single HTTP byte range cannot be satisfied."""


def resolve_stored_audio(
    storage_key: str | None,
    *,
    storage_root: Path,
    media_types: Mapping[str, str],
) -> StoredAudioFile | None:
    """Resolve a storage key without allowing it to escape its configured root."""
    if not storage_key or "\x00" in storage_key:
        return None

    normalized_key = storage_key.replace("\\", "/")
    posix_key = PurePosixPath(normalized_key)
    windows_key = PureWindowsPath(normalized_key)
    if (
        posix_key.is_absolute()
        or windows_key.is_absolute()
        or bool(windows_key.drive)
        or not posix_key.parts
        or any(part in {".", ".."} for part in posix_key.parts)
    ):
        return None

    media_type = media_types.get(posix_key.suffix.lower())
    if media_type is None:
        return None

    try:
        resolved_root = storage_root.expanduser().resolve()
        candidate = (resolved_root / Path(*posix_key.parts)).resolve(strict=True)
        if not candidate.is_relative_to(resolved_root) or not candidate.is_file():
            return None
        if candidate.stat().st_size <= 0:
            return None
    except (OSError, RuntimeError):
        return None

    return StoredAudioFile(path=candidate, media_type=media_type)


def parse_range_header(range_header: str | None, *, file_size: int) -> ByteRange | None:
    """Parse one byte range, including open-ended and suffix forms."""
    if range_header is None:
        return None
    if file_size <= 0:
        raise InvalidRangeError

    unit, separator, value = range_header.strip().partition("=")
    if separator != "=" or unit.strip().lower() != "bytes" or "," in value:
        raise InvalidRangeError

    start_text, dash, end_text = value.strip().partition("-")
    if dash != "-" or (not start_text and not end_text):
        raise InvalidRangeError

    if not start_text:
        if not end_text.isdecimal():
            raise InvalidRangeError
        suffix_length = int(end_text)
        if suffix_length <= 0:
            raise InvalidRangeError
        return ByteRange(start=max(file_size - suffix_length, 0), end=file_size - 1)

    if not start_text.isdecimal() or (end_text and not end_text.isdecimal()):
        raise InvalidRangeError

    start = int(start_text)
    if start >= file_size:
        raise InvalidRangeError

    end = file_size - 1 if not end_text else min(int(end_text), file_size - 1)
    if end < start:
        raise InvalidRangeError
    return ByteRange(start=start, end=end)


def iter_audio_bytes(
    file_handle: BinaryIO,
    *,
    byte_range: ByteRange,
    chunk_size: int = AUDIO_STREAM_CHUNK_SIZE,
) -> Iterator[bytes]:
    """Yield only the requested bytes and always close the underlying file."""
    try:
        file_handle.seek(byte_range.start)
        remaining = byte_range.length
        while remaining > 0:
            chunk = file_handle.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        file_handle.close()
