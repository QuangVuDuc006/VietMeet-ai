from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from evaluation.real_meeting.privacy import ConsentRegistry, validate_private_root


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

    with pytest.raises(ValueError, match="link or reparse"):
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

    with pytest.raises(ValueError, match="link or reparse"):
        location.resolve_output(PurePosixPath("result.json"))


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


def test_private_location_stores_resolved_roots(tmp_path: Path) -> None:
    location = _location(tmp_path)

    assert location.root == location.root.resolve()
    assert location.repository_root == location.repository_root.resolve()
    assert os.path.isabs(location.root)
