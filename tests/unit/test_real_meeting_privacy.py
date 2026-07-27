from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from vietmeet.evaluation.real_meeting.privacy import (
    ConsentRegistry,
    ValidatedPrivateLocation,
    validate_private_root,
)


def _location(tmp_path: Path):
    repository = tmp_path / "repository"
    private = tmp_path / "private"
    repository.mkdir()
    private.mkdir()
    return validate_private_root(private, repository)


@pytest.mark.parametrize("relationship", ["equal", "private_inside", "repository_inside"])
def test_private_root_rejects_repository_ancestry_in_both_directions(
    tmp_path: Path, relationship: str
) -> None:
    outer = tmp_path / "outer"
    outer.mkdir()
    if relationship == "equal":
        private = repository = outer
    elif relationship == "private_inside":
        repository = outer
        private = outer / "private"
        private.mkdir()
    else:
        private = outer
        repository = outer / "repository"
        repository.mkdir()

    with pytest.raises(ValueError, match="separate"):
        validate_private_root(private, repository)


def test_validated_private_location_requires_opaque_factory_capability(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    private = tmp_path / "private"
    repository.mkdir()
    private.mkdir()

    with pytest.raises(TypeError, match="validated capability"):
        ValidatedPrivateLocation(private, repository)

    location = validate_private_root(private, repository)
    assert isinstance(location, ValidatedPrivateLocation)


@pytest.mark.parametrize(
    "relative_path",
    [
        PurePosixPath("../escape.txt"),
        PurePosixPath("/absolute.txt"),
        PurePosixPath("//server/share/secret.txt"),
        PurePosixPath("C:/secret.txt"),
        PurePosixPath(r"folder\secret.txt"),
        PurePosixPath("folder/secret.txt:stream"),
        PurePosixPath("folder/trailing. "),
        PurePosixPath("CON/secret.txt"),
        PurePosixPath("."),
    ],
)
def test_confined_paths_reject_traversal_absolute_unc_and_windows_forms(
    tmp_path: Path, relative_path: PurePosixPath
) -> None:
    location = _location(tmp_path)

    with pytest.raises(ValueError, match="relative POSIX"):
        location.resolve_output(relative_path)


def test_resolve_input_requires_an_existing_regular_file(tmp_path: Path) -> None:
    location = _location(tmp_path)

    with pytest.raises(FileNotFoundError, match="private input"):
        location.resolve_input(PurePosixPath("missing.json"))


def test_confined_input_rejects_symlink_or_reparse_escape(tmp_path: Path) -> None:
    location = _location(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("synthetic", encoding="utf-8")
    link = location.root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a directory link: {error}")

    with pytest.raises(ValueError, match="link or reparse"):
        location.resolve_input(PurePosixPath("link/secret.txt"))


@pytest.mark.skipif(os.name != "nt", reason="Windows junction semantics only")
def test_confined_input_rejects_a_real_windows_junction(tmp_path: Path) -> None:
    location = _location(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("synthetic", encoding="utf-8")
    junction = location.root / "junction"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        reason = (result.stderr or result.stdout or "host rejected mklink /J").strip()
        pytest.skip(f"host cannot create a Windows junction: {reason}")
    try:
        with pytest.raises(ValueError, match="link or reparse"):
            location.resolve_input(PurePosixPath("junction/secret.txt"))
    finally:
        os.rmdir(junction)


def test_capability_owned_reads_do_not_delegate_to_path_read_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    location = _location(tmp_path)
    (location.root / "safe.txt").write_bytes("nội dung hư cấu".encode())

    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("unconfined Path.read_* helper was called")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    assert location.read_bytes(PurePosixPath("safe.txt")) == "nội dung hư cấu".encode()
    assert location.read_text(PurePosixPath("safe.txt")) == "nội dung hư cấu"


def test_capability_owned_read_compares_open_handle_identity_after_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    location = _location(tmp_path)
    (location.root / "safe.bin").write_bytes(b"synthetic")
    monkeypatch.setattr(
        "vietmeet.evaluation.real_meeting.privacy.os.fstat",
        lambda _descriptor: SimpleNamespace(st_dev=-1, st_ino=-1),
    )

    with pytest.raises(ValueError, match="changed during open"):
        location.read_bytes(PurePosixPath("safe.bin"))


def test_capability_owned_read_sanitizes_filesystem_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    location = _location(tmp_path)
    (location.root / "safe.bin").write_bytes(b"synthetic")
    canary = "PRIVATE_PATH_CANARY"

    def fail_open(*args: object, **kwargs: object) -> object:
        raise OSError(canary)

    monkeypatch.setattr("builtins.open", fail_open)

    with pytest.raises(ValueError) as caught:
        location.read_bytes(PurePosixPath("safe.bin"))

    assert canary not in str(caught.value)
    assert caught.value.__cause__ is None


def test_output_parent_is_revalidated_after_parent_replacement(tmp_path: Path) -> None:
    location = _location(tmp_path)
    parent = location.root / "reports"
    parent.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    assert location.resolve_output(PurePosixPath("reports/result.json")) == (parent / "result.json")

    parent.rmdir()
    try:
        parent.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a directory link: {error}")

    with pytest.raises(ValueError, match="link or reparse|changed"):
        location.resolve_output(PurePosixPath("reports/result.json"))
    assert not (outside / "result.json").exists()


def test_private_root_is_revalidated_after_root_replacement(tmp_path: Path) -> None:
    location = _location(tmp_path)
    original_root = location.root
    outside = tmp_path / "outside"
    outside.mkdir()
    original_root.rmdir()
    try:
        original_root.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host cannot create a directory link: {error}")

    with pytest.raises(ValueError, match="link or reparse|changed"):
        location.resolve_output(PurePosixPath("result.json"))


def test_private_root_rejects_regular_directory_replacement(tmp_path: Path) -> None:
    location = _location(tmp_path)
    original_root = location.root
    original_root.rename(tmp_path / "renamed_private")
    original_root.mkdir()

    with pytest.raises(ValueError, match="root changed"):
        location.resolve_output(PurePosixPath("result.json"))


def test_output_parent_rejects_regular_directory_replacement(tmp_path: Path) -> None:
    location = _location(tmp_path)
    parent = location.root / "reports"
    parent.mkdir()
    location.resolve_output(PurePosixPath("reports/result.json"))
    parent.rename(location.root / "reports_old")
    parent.mkdir()

    with pytest.raises(ValueError, match="directory changed"):
        location.resolve_output(PurePosixPath("reports/result.json"))


@pytest.mark.skipif(os.name != "nt", reason="Windows path case aliases only")
def test_output_parent_anchor_cannot_be_bypassed_with_windows_case_alias(
    tmp_path: Path,
) -> None:
    location = _location(tmp_path)
    parent = location.root / "reports"
    parent.mkdir()
    location.resolve_output(PurePosixPath("reports/result.json"))
    parent.rename(location.root / "reports_old")
    parent.mkdir()

    with pytest.raises(ValueError, match="directory changed"):
        location.resolve_output(PurePosixPath("Reports/result.json"))


def test_missing_output_parent_cannot_appear_unanchored_before_write(tmp_path: Path) -> None:
    location = _location(tmp_path)
    target = location.resolve_output(PurePosixPath("reports/result.json"))
    target.parent.mkdir()

    with pytest.raises(ValueError, match="appeared outside capability"):
        location.resolve_output(PurePosixPath("reports/result.json"))


def test_capability_can_create_and_anchor_a_legitimate_new_output_directory(
    tmp_path: Path,
) -> None:
    location = _location(tmp_path)
    expected = location.resolve_output(PurePosixPath("reports/result.json"))

    created = location.create_output_directory(PurePosixPath("reports"))

    assert created == location.root / "reports"
    assert location.resolve_output(PurePosixPath("reports/result.json")) == expected


def test_read_rejects_regular_private_root_replacement(tmp_path: Path) -> None:
    location = _location(tmp_path)
    (location.root / "safe.txt").write_text("synthetic", encoding="utf-8")
    location.read_bytes(PurePosixPath("safe.txt"))
    original_root = location.root
    original_root.rename(tmp_path / "renamed_private")
    original_root.mkdir()

    with pytest.raises(ValueError, match="root changed"):
        location.read_bytes(PurePosixPath("safe.txt"))


def test_link_metadata_errors_are_safe_and_unchained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = "PRIVATE_LSTAT_CANARY"

    def fail_lstat(self: Path) -> object:
        raise OSError(canary)

    monkeypatch.setattr(Path, "lstat", fail_lstat)

    with pytest.raises(ValueError) as caught:
        import vietmeet.evaluation.real_meeting.privacy as privacy

        privacy._is_link_or_reparse(tmp_path / "anything")

    assert canary not in str(caught.value)
    assert caught.value.__cause__ is None


def _write_registry(
    location, records: list[dict[str, object]], *, version: str = "consent_registry_v1"
):
    path = location.root / "consent.json"
    path.write_text(
        json.dumps({"schema_version": version, "records": records}),
        encoding="utf-8",
    )
    return ConsentRegistry.load(location, PurePosixPath("consent.json"))


def _consent_record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "reference": "synthetic_consent_001",
        "form_version": "1.0",
        "allowed_purposes": ["benchmark"],
        "signed_at": "2026-01-01T00:00:00Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "state": "active",
        "withdrawn_at": None,
    }
    record.update(overrides)
    return record


def test_consent_registry_is_versioned_and_strict(tmp_path: Path) -> None:
    location = _location(tmp_path)

    with pytest.raises(ValueError, match="schema version"):
        _write_registry(location, [_consent_record()], version="consent_registry_v2")

    with pytest.raises(ValueError, match="unknown field"):
        _write_registry(location, [_consent_record(identity="private name")])


@pytest.mark.parametrize(
    ("reference", "purpose", "at", "overrides", "expected_code"),
    [
        (
            "missing",
            "benchmark",
            datetime(2026, 6, 1, tzinfo=UTC),
            {},
            "consent_missing",
        ),
        (
            "synthetic_consent_001",
            "publication",
            datetime(2026, 6, 1, tzinfo=UTC),
            {},
            "consent_scope_mismatch",
        ),
        (
            "synthetic_consent_001",
            "benchmark",
            datetime(2028, 1, 1, tzinfo=UTC),
            {},
            "consent_expired",
        ),
        (
            "synthetic_consent_001",
            "benchmark",
            datetime(2026, 6, 1, tzinfo=UTC),
            {"state": "withdrawn", "withdrawn_at": "2026-05-01T00:00:00Z"},
            "consent_withdrawn",
        ),
    ],
)
def test_consent_verification_fails_closed(
    tmp_path: Path,
    reference: str,
    purpose: str,
    at: datetime,
    overrides: dict[str, object],
    expected_code: str,
) -> None:
    location = _location(tmp_path)
    registry = _write_registry(location, [_consent_record(**overrides)])

    decision = registry.verify(reference, purpose, at)

    assert decision.allowed is False
    assert decision.code == expected_code
    assert "synthetic_consent_001" not in decision.message
    assert "private" not in decision.message


def test_withdrawal_after_dataset_freeze_still_invalidates_current_consent(
    tmp_path: Path,
) -> None:
    location = _location(tmp_path)
    registry = _write_registry(
        location,
        [
            _consent_record(
                state="withdrawn",
                withdrawn_at="2026-05-01T00:00:00Z",
            )
        ],
    )
    dataset_frozen_at = datetime(2026, 4, 1, tzinfo=UTC)
    validation_time = datetime(2026, 6, 1, tzinfo=UTC)

    assert registry.verify("synthetic_consent_001", "benchmark", dataset_frozen_at).allowed
    assert not registry.verify("synthetic_consent_001", "benchmark", validation_time).allowed


def test_consent_registry_rejects_duplicate_references_and_naive_verification_time(
    tmp_path: Path,
) -> None:
    location = _location(tmp_path)
    with pytest.raises(ValueError, match="duplicate consent reference"):
        _write_registry(location, [_consent_record(), _consent_record()])

    registry = _write_registry(location, [_consent_record()])
    with pytest.raises(ValueError, match="timezone-aware"):
        registry.verify("synthetic_consent_001", "benchmark", datetime(2026, 6, 1))


def test_consent_registry_rejects_inconsistent_withdrawal_state(tmp_path: Path) -> None:
    location = _location(tmp_path)

    with pytest.raises(ValueError, match="withdrawal state"):
        _write_registry(
            location,
            [_consent_record(state="active", withdrawn_at="2026-05-01T00:00:00Z")],
        )


@pytest.mark.parametrize(
    ("at", "allowed", "code"),
    [
        (datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC), False, "consent_not_yet_signed"),
        (datetime(2026, 1, 1, tzinfo=UTC), True, "consent_allowed"),
        (datetime(2027, 1, 1, tzinfo=UTC), False, "consent_expired"),
    ],
)
def test_consent_boundaries_are_closed_and_deterministic(
    tmp_path: Path, at: datetime, allowed: bool, code: str
) -> None:
    location = _location(tmp_path)
    registry = _write_registry(location, [_consent_record()])

    decision = registry.verify("synthetic_consent_001", "benchmark", at)

    assert decision.allowed is allowed
    assert decision.code == code


def test_consent_withdrawal_takes_effect_at_exact_recorded_time(tmp_path: Path) -> None:
    location = _location(tmp_path)
    registry = _write_registry(
        location,
        [_consent_record(state="withdrawn", withdrawn_at="2026-05-01T00:00:00Z")],
    )

    decision = registry.verify(
        "synthetic_consent_001", "benchmark", datetime(2026, 5, 1, tzinfo=UTC)
    )

    assert not decision.allowed
    assert decision.code == "consent_withdrawn"


def test_consent_registry_rejects_duplicate_json_keys(tmp_path: Path) -> None:
    location = _location(tmp_path)
    (location.root / "consent.json").write_text(
        '{"schema_version":"consent_registry_v1",'
        '"schema_version":"consent_registry_v1","records":[]}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate JSON key"):
        ConsentRegistry.load(location, PurePosixPath("consent.json"))


def test_consent_parse_errors_do_not_chain_private_payload_exceptions(tmp_path: Path) -> None:
    location = _location(tmp_path)
    (location.root / "consent.json").write_text("{PRIVATE_CANARY", encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        ConsentRegistry.load(location, PurePosixPath("consent.json"))

    assert "PRIVATE_CANARY" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_malformed_signed_at_does_not_chain_private_datetime_payload(tmp_path: Path) -> None:
    location = _location(tmp_path)
    (location.root / "consent.json").write_text(
        json.dumps(
            {
                "schema_version": "consent_registry_v1",
                "records": [_consent_record(signed_at="PRIVATE_SIGNED_AT_CANARY")],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError) as caught:
        ConsentRegistry.load(location, PurePosixPath("consent.json"))

    assert "PRIVATE_SIGNED_AT_CANARY" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_private_location_stores_resolved_roots(tmp_path: Path) -> None:
    location = _location(tmp_path)

    assert location.root == location.root.resolve()
    assert location.repository_root == location.repository_root.resolve()
    assert os.path.isabs(location.root)
