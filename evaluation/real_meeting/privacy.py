"""Private-root capabilities and fail-closed consent verification."""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Literal

_CONSENT_SCHEMA_VERSION = "consent_registry_v1"
_CONSENT_FIELDS = frozenset(
    {
        "reference",
        "form_version",
        "allowed_purposes",
        "signed_at",
        "expires_at",
        "state",
        "withdrawn_at",
    }
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)
_CAPABILITY_TOKEN = object()


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key in private registry")
        result[key] = value
    return result


def _is_link_or_reparse(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        raise ValueError("private path metadata is unavailable") from None
    if stat.S_ISLNK(metadata.st_mode):
        return True
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _assert_no_links(path: Path) -> None:
    absolute = path.absolute()
    components = [*reversed(absolute.parents), absolute]
    for component in components:
        if _is_link_or_reparse(component):
            raise ValueError("private path contains a link or reparse point")


def _file_identity(metadata: object) -> tuple[object, object]:
    return (getattr(metadata, "st_dev", None), getattr(metadata, "st_ino", None))


def _path_identity(path: Path) -> tuple[object, object]:
    try:
        return _file_identity(os.stat(path, follow_symlinks=False))
    except OSError:
        raise ValueError("private path identity is unavailable") from None


def _validate_relative_path(relative_path: PurePosixPath) -> None:
    if not isinstance(relative_path, PurePosixPath):
        raise TypeError("private paths must use PurePosixPath")
    parts = relative_path.parts
    if (
        relative_path.is_absolute()
        or not parts
        or any(part in {"", ".", ".."} for part in parts)
        or any(
            "\\" in part
            or ":" in part
            or part.endswith((".", " "))
            or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
            for part in parts
        )
    ):
        raise ValueError("private path must be a confined relative POSIX path")


@dataclass(frozen=True, slots=True, init=False)
class ValidatedPrivateLocation:
    """Capability proving a private root is separate from the repository."""

    root: Path
    repository_root: Path
    _root_identity: tuple[object, object]
    _directory_anchors: dict[tuple[str, ...], tuple[object, object]]
    _pending_directories: set[tuple[str, ...]]

    def __init__(
        self,
        root: Path,
        repository_root: Path,
        *,
        _token: object | None = None,
        _root_identity: tuple[object, object] | None = None,
    ) -> None:
        if _token is not _CAPABILITY_TOKEN:
            raise TypeError("validated capability required")
        object.__setattr__(self, "root", root)
        object.__setattr__(self, "repository_root", repository_root)
        object.__setattr__(self, "_root_identity", _root_identity or _path_identity(root))
        object.__setattr__(self, "_directory_anchors", {})
        object.__setattr__(self, "_pending_directories", set())

    @staticmethod
    def _directory_key(parts: list[str]) -> tuple[str, ...]:
        return tuple(os.path.normcase(part) for part in parts)

    def _assert_anchors(self, relative_path: PurePosixPath) -> None:
        if _path_identity(self.root) != self._root_identity:
            raise ValueError("private root changed after validation")
        current = self.root
        prefix: list[str] = []
        for part in relative_path.parts[:-1]:
            prefix.append(part)
            current = current / part
            try:
                exists = current.exists()
            except OSError:
                raise ValueError("private directory identity is unavailable") from None
            if not exists:
                self._pending_directories.add(self._directory_key(prefix))
                continue
            key = self._directory_key(prefix)
            if key in self._pending_directories:
                raise ValueError("private directory appeared outside capability")
            try:
                is_directory = current.is_dir()
            except OSError:
                raise ValueError("private directory identity is unavailable") from None
            if not is_directory:
                continue
            identity = _path_identity(current)
            previous = self._directory_anchors.get(key)
            if previous is None:
                self._directory_anchors[key] = identity
            elif previous != identity:
                raise ValueError("private directory changed after validation")

    def _resolve(self, relative_path: PurePosixPath) -> Path:
        _validate_relative_path(relative_path)
        self._assert_anchors(relative_path)
        candidate = self.root.joinpath(*relative_path.parts)
        _assert_no_links(candidate)
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise ValueError("private path escapes its validated root")
        return resolved

    def resolve_input(self, relative_path: PurePosixPath) -> Path:
        """Resolve an existing regular input without exposing its path on failure."""

        resolved = self._resolve(relative_path)
        try:
            regular_file = resolved.is_file()
        except OSError:
            regular_file = False
        if not regular_file or _is_link_or_reparse(resolved):
            raise FileNotFoundError("private input does not exist or is not a regular file")
        return resolved

    def read_bytes(self, relative_path: PurePosixPath) -> bytes:
        """Open a confined file and verify its path identity before reading bytes."""

        resolved = self.resolve_input(relative_path)
        try:
            with open(resolved, "rb") as handle:
                post_open = self._resolve(relative_path)
                post_stat = os.stat(post_open, follow_symlinks=False)
                handle_stat = os.fstat(handle.fileno())
                if not stat.S_ISREG(post_stat.st_mode) or _file_identity(
                    post_stat
                ) != _file_identity(handle_stat):
                    raise ValueError("private input changed during open")
                return handle.read()
        except ValueError:
            raise
        except OSError:
            raise ValueError("private input could not be read") from None

    def read_text(self, relative_path: PurePosixPath, *, encoding: str = "utf-8") -> str:
        """Read text through the same capability-owned byte handle."""

        data = self.read_bytes(relative_path)
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            raise ValueError("private input is not valid text") from None

    def resolve_output(self, relative_path: PurePosixPath) -> Path:
        """Resolve an output and re-check every extant parent for link swaps."""

        resolved = self._resolve(relative_path)
        if resolved.exists() and (not resolved.is_file() or _is_link_or_reparse(resolved)):
            raise ValueError("private output is not a regular file")
        return resolved

    def create_output_directory(self, relative_path: PurePosixPath) -> Path:
        """Create and anchor a new output directory through this capability."""

        _validate_relative_path(relative_path)
        self._assert_anchors(PurePosixPath(*relative_path.parts, "__directory__"))
        current = self.root
        prefix: list[str] = []
        for part in relative_path.parts:
            prefix.append(part)
            current = current / part
            key = self._directory_key(prefix)
            _assert_no_links(current)
            try:
                exists = current.exists()
            except OSError:
                raise ValueError("private directory identity is unavailable") from None
            if exists:
                if key in self._pending_directories:
                    raise ValueError("private directory appeared outside capability")
                if not current.is_dir():
                    raise ValueError("private output directory is not a directory")
            else:
                try:
                    current.mkdir()
                except OSError:
                    raise ValueError("private output directory could not be created") from None
            identity = _path_identity(current)
            previous = self._directory_anchors.get(key)
            if previous is not None and previous != identity:
                raise ValueError("private directory changed after validation")
            self._directory_anchors[key] = identity
            self._pending_directories.discard(key)
        return current


def validate_private_root(private_root: Path, repository_root: Path) -> ValidatedPrivateLocation:
    """Validate and capture two disjoint, absolute directory roots."""

    private_lexical = Path(private_root)
    repository_lexical = Path(repository_root)
    if not private_lexical.is_absolute() or not repository_lexical.is_absolute():
        raise ValueError("private and repository roots must be absolute")
    _assert_no_links(private_lexical)
    _assert_no_links(repository_lexical)
    if not private_lexical.is_dir() or not repository_lexical.is_dir():
        raise ValueError("private and repository roots must be existing directories")
    private = private_lexical.resolve(strict=True)
    repository = repository_lexical.resolve(strict=True)
    if (
        private == repository
        or private.is_relative_to(repository)
        or repository.is_relative_to(private)
    ):
        raise ValueError("private data and repository must use separate directory trees")
    return ValidatedPrivateLocation(
        root=private,
        repository_root=repository,
        _token=_CAPABILITY_TOKEN,
        _root_identity=_path_identity(private),
    )


@dataclass(frozen=True, slots=True)
class ConsentDecision:
    allowed: bool
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class _ConsentRecord:
    reference: str
    form_version: str
    allowed_purposes: frozenset[str]
    signed_at: datetime
    expires_at: datetime | None
    state: Literal["active", "withdrawn"]
    withdrawn_at: datetime | None


@dataclass(frozen=True, slots=True)
class ConsentRegistry:
    """An immutable, versioned private consent snapshot."""

    _records: dict[str, _ConsentRecord]

    @classmethod
    def load(
        cls, location: ValidatedPrivateLocation, relative_path: PurePosixPath
    ) -> ConsentRegistry:
        try:
            text = location.read_text(relative_path)
        except ValueError:
            raise ValueError("consent registry could not be read") from None
        try:
            payload = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
        except UnicodeDecodeError:
            raise ValueError("consent registry must be valid UTF-8") from None
        except json.JSONDecodeError:
            raise ValueError("consent registry must be valid JSON") from None
        if not isinstance(payload, dict):
            raise ValueError("consent registry must be a JSON object")
        if set(payload) != {"schema_version", "records"}:
            raise ValueError("consent registry contains an unknown field or missing field")
        if payload["schema_version"] != _CONSENT_SCHEMA_VERSION:
            raise ValueError("unsupported consent registry schema version")
        raw_records = payload["records"]
        if not isinstance(raw_records, list):
            raise ValueError("consent registry records must be a list")

        records: dict[str, _ConsentRecord] = {}
        for raw in raw_records:
            record = _parse_record(raw)
            if record.reference in records:
                raise ValueError("duplicate consent reference")
            records[record.reference] = record
        return cls(records)

    def verify(self, reference: str, purpose: str, at: datetime) -> ConsentDecision:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("consent verification time must be timezone-aware")
        record = self._records.get(reference)
        if record is None:
            return _denied("consent_missing", "Consent reference is not registered.")
        if purpose not in record.allowed_purposes:
            return _denied("consent_scope_mismatch", "Consent does not cover this purpose.")
        if at < record.signed_at:
            return _denied("consent_not_yet_signed", "Consent was not active at this time.")
        if record.withdrawn_at is not None and at >= record.withdrawn_at:
            return _denied("consent_withdrawn", "Consent was withdrawn before validation.")
        if record.state == "withdrawn" and record.withdrawn_at is None:
            return _denied("consent_withdrawn", "Consent is withdrawn.")
        if record.expires_at is not None and at >= record.expires_at:
            return _denied("consent_expired", "Consent expired before validation.")
        return ConsentDecision(True, "consent_allowed", "Consent permits this purpose.")


def _denied(code: str, message: str) -> ConsentDecision:
    return ConsentDecision(False, code, message)


def _parse_record(raw: object) -> _ConsentRecord:
    if not isinstance(raw, dict):
        raise ValueError("consent record must be a JSON object")
    if set(raw) != _CONSENT_FIELDS:
        raise ValueError("consent record contains an unknown field or missing field")
    reference = raw["reference"]
    form_version = raw["form_version"]
    purposes = raw["allowed_purposes"]
    state = raw["state"]
    if not isinstance(reference, str) or not reference:
        raise ValueError("consent reference must be a non-empty string")
    if not isinstance(form_version, str) or not form_version:
        raise ValueError("consent form version must be a non-empty string")
    if (
        not isinstance(purposes, list)
        or not purposes
        or any(not isinstance(item, str) or not item for item in purposes)
        or len(set(purposes)) != len(purposes)
    ):
        raise ValueError("allowed consent purposes must be unique non-empty strings")
    if state not in {"active", "withdrawn"}:
        raise ValueError("consent state is invalid")
    signed_at = _parse_datetime(raw["signed_at"], "signed_at", required=True)
    expires_at = _parse_datetime(raw["expires_at"], "expires_at", required=False)
    withdrawn_at = _parse_datetime(raw["withdrawn_at"], "withdrawn_at", required=False)
    assert signed_at is not None
    if expires_at is not None and expires_at <= signed_at:
        raise ValueError("consent expiry must follow signing")
    if withdrawn_at is not None and withdrawn_at < signed_at:
        raise ValueError("consent withdrawal cannot precede signing")
    if (state == "active") != (withdrawn_at is None):
        raise ValueError("consent withdrawal state is inconsistent")
    return _ConsentRecord(
        reference=reference,
        form_version=form_version,
        allowed_purposes=frozenset(purposes),
        signed_at=signed_at,
        expires_at=expires_at,
        state=state,
        withdrawn_at=withdrawn_at,
    )


def _parse_datetime(value: object, field: str, *, required: bool) -> datetime | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"consent {field} must be an ISO datetime")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"consent {field} must be an ISO datetime") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"consent {field} must be timezone-aware")
    return parsed
