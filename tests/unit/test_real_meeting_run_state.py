from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from vietmeet.evaluation.real_meeting import run_state as run_state_module
from vietmeet.evaluation.real_meeting.privacy import validate_private_root
from vietmeet.evaluation.real_meeting.run_state import (
    ArtifactRecord,
    RunFailure,
    RunJournal,
    RunState,
)
from vietmeet.evaluation.real_meeting.schema import RunRecord

_RUN_STATE_REPLACE = "vietmeet.evaluation.real_meeting.run_state.os.replace"


def _location(tmp_path: Path):
    repository = tmp_path / "repository"
    private = tmp_path / "private"
    repository.mkdir()
    private.mkdir()
    return validate_private_root(private, repository)


def _record(*, status: str = "running") -> RunRecord:
    started_at = datetime(2026, 7, 22, 1, 2, 3, tzinfo=UTC)
    return RunRecord(
        run_id="synthetic_run_001",
        experiment_id="synthetic_experiment_001",
        dataset_hash=f"sha256:{'1' * 64}",
        test_hash=f"sha256:{'2' * 64}",
        config_hash=f"sha256:{'3' * 64}",
        model_hash=f"sha256:{'4' * 64}",
        status=status,
        started_at=started_at,
        completed_at=started_at if status != "running" else None,
    )


def _create_journal(tmp_path: Path) -> RunJournal:
    return RunJournal.create(
        _location(tmp_path), PurePosixPath("runs/synthetic_run_001"), _record()
    )


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _artifact(location, relative_path: PurePosixPath, data: bytes) -> ArtifactRecord:
    location.create_output_directory(relative_path.parent)
    target = location.resolve_output(relative_path)
    target.write_bytes(data)
    return ArtifactRecord(
        relative_path=relative_path,
        sha256=f"sha256:{hashlib.sha256(data).hexdigest()}",
        size_bytes=len(data),
    )


def test_run_state_values_are_compatible_with_strict_run_record() -> None:
    record = _record(status=RunState.RUNNING)

    assert record.status == "running"
    assert RunState.COMPLETED_WITH_FAILURES.value == "completed_with_failures"


def test_create_writes_initial_running_record_before_any_checkpoint(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)
    run_directory = journal.location.root / "runs" / "synthetic_run_001"

    persisted = _read_json(run_directory / "run.json")

    assert persisted["status"] == "running"
    assert persisted["run_id"] == "synthetic_run_001"
    assert list((run_directory / "checkpoints").iterdir()) == []
    assert not (run_directory / "_COMPLETE").exists()


def test_create_requires_a_running_record_and_a_new_run_path(tmp_path: Path) -> None:
    location = _location(tmp_path)
    run_path = PurePosixPath("runs/synthetic_run_001")

    with pytest.raises(ValueError, match="running"):
        RunJournal.create(location, run_path, _record(status="failed"))

    RunJournal.create(location, run_path, _record())
    with pytest.raises(FileExistsError, match="already exists"):
        RunJournal.create(location, run_path, _record())


@pytest.mark.parametrize("existing", ["empty", "content", "checkpoint"])
def test_create_rejects_any_preexisting_run_directory(tmp_path: Path, existing: str) -> None:
    location = _location(tmp_path)
    run_directory = location.root / "runs" / "synthetic_run_001"
    run_directory.mkdir(parents=True)
    if existing == "content":
        (run_directory / "unexpected.json").write_text("{}\n", encoding="utf-8")
    elif existing == "checkpoint":
        checkpoints = run_directory / "checkpoints"
        checkpoints.mkdir()
        (checkpoints / "synthetic_meeting_001.json").write_text("{}\n", encoding="utf-8")

    with pytest.raises(FileExistsError, match="run directory already exists"):
        RunJournal.create(location, PurePosixPath("runs/synthetic_run_001"), _record())


def test_initial_record_commit_precedes_checkpoint_directory_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    location = _location(tmp_path)
    real_replace = os.replace

    def interrupt_initial_record(source: object, destination: object) -> None:
        if Path(destination).name == "run.json":
            raise OSError("synthetic initial-record interruption")
        real_replace(source, destination)

    monkeypatch.setattr(_RUN_STATE_REPLACE, interrupt_initial_record)

    with pytest.raises(ValueError, match="atomic write failed"):
        RunJournal.create(location, PurePosixPath("runs/synthetic_run_001"), _record())

    run_directory = location.root / "runs" / "synthetic_run_001"
    assert not (run_directory / "run.json").exists()
    assert not (run_directory / "checkpoints").exists()


def test_checkpoint_is_atomic_and_duplicate_meeting_is_rejected(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)

    journal.checkpoint("synthetic_meeting_001", {"outcome": "success", "segments": 2})

    checkpoint = (
        journal.location.root
        / "runs"
        / "synthetic_run_001"
        / "checkpoints"
        / "synthetic_meeting_001.json"
    )
    assert _read_json(checkpoint) == {
        "meeting_id": "synthetic_meeting_001",
        "payload": {"outcome": "success", "segments": 2},
    }
    with pytest.raises(ValueError, match="duplicate checkpoint"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "failed"})


def test_checkpoint_rejects_unsafe_ids_and_non_json_payloads(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)

    with pytest.raises(ValueError, match="meeting_id"):
        journal.checkpoint("../private", {"outcome": "success"})
    with pytest.raises(ValueError, match="JSON"):
        journal.checkpoint("synthetic_meeting_001", {"invalid": object()})


def test_interrupted_checkpoint_leaves_no_partial_target_or_completion_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    real_replace = os.replace

    def interrupt(source: object, destination: object) -> None:
        if Path(destination).name == "synthetic_meeting_001.json":
            raise OSError("synthetic interruption")
        real_replace(source, destination)

    monkeypatch.setattr("vietmeet.evaluation.real_meeting.run_state.os.replace", interrupt)

    with pytest.raises(ValueError, match="atomic write failed"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert not (run_directory / "checkpoints" / "synthetic_meeting_001.json").exists()
    assert not (run_directory / "_COMPLETE").exists()
    assert _read_json(run_directory / "run.json")["status"] == "running"
    assert list(run_directory.rglob("*.tmp")) == []


def test_parent_swap_between_temp_resolution_and_open_leaks_no_private_bytes_or_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    checkpoint_directory = run_directory / "checkpoints"
    replaced_directory = run_directory / "checkpoints_replaced"
    private_canary = "PRIVATE_CHECKPOINT_PAYLOAD_CANARY"
    real_open = open
    swapped = False

    def swap_before_open(file: object, mode: str = "r", *args: object, **kwargs: object):
        nonlocal swapped
        candidate = Path(file)
        if not swapped and mode == "xb" and candidate.parent == checkpoint_directory:
            checkpoint_directory.rename(replaced_directory)
            checkpoint_directory.mkdir()
            swapped = True
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", swap_before_open)

    with pytest.raises(ValueError, match="changed|atomic write failed"):
        journal.checkpoint("synthetic_meeting_001", {"private_value": private_canary})

    assert swapped
    assert list(checkpoint_directory.iterdir()) == []
    assert list(replaced_directory.iterdir()) == []
    assert private_canary.encode() not in b"".join(
        path.read_bytes() for path in run_directory.rglob("*") if path.is_file()
    )


def test_temp_substitution_after_close_before_replace_cannot_publish_attacker_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    checkpoint_directory = run_directory / "checkpoints"
    private_canary = "PRIVATE_CHECKPOINT_PAYLOAD_CANARY"
    attacker_bytes = b"attacker-substitution"
    real_resolve_output = type(journal.location).resolve_output
    temporary_resolutions = 0
    substituted = False

    def substitute_after_close(location, relative_path: PurePosixPath):
        nonlocal temporary_resolutions, substituted
        if (
            relative_path.parent == PurePosixPath("runs/synthetic_run_001/checkpoints")
            and relative_path.name.startswith(".synthetic_meeting_001.json.")
            and relative_path.name.endswith(".tmp")
        ):
            temporary_resolutions += 1
        resolved = real_resolve_output(location, relative_path)
        if temporary_resolutions == 4 and not substituted:
            resolved.unlink()
            resolved.write_bytes(attacker_bytes)
            substituted = True
        return resolved

    monkeypatch.setattr(type(journal.location), "resolve_output", substitute_after_close)

    with pytest.raises(ValueError, match="temporary output changed"):
        journal.checkpoint("synthetic_meeting_001", {"private_value": private_canary})

    assert substituted
    assert not (checkpoint_directory / "synthetic_meeting_001.json").exists()
    assert private_canary.encode() not in b"".join(
        path.read_bytes() for path in run_directory.rglob("*") if path.is_file()
    )


def test_replace_boundary_substitution_is_detected_and_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    checkpoint = run_directory / "checkpoints" / "synthetic_meeting_001.json"
    attacker_bytes = b"attacker-replace-boundary"
    real_replace = os.replace
    substituted = False

    def substitute_at_replace(source: object, destination: object) -> None:
        nonlocal substituted
        source_path = Path(source)
        if Path(destination) == checkpoint and not substituted:
            source_path.unlink()
            source_path.write_bytes(attacker_bytes)
            substituted = True
        real_replace(source, destination)

    monkeypatch.setattr(_RUN_STATE_REPLACE, substitute_at_replace)

    with pytest.raises(ValueError, match="atomic write verification failed"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})

    assert substituted
    assert not checkpoint.exists()
    assert not (run_directory / "_COMPLETE").exists()
    assert attacker_bytes not in b"".join(
        path.read_bytes() for path in run_directory.rglob("*") if path.is_file()
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows path case aliases only")
def test_checkpoint_ids_cannot_bypass_duplicates_with_windows_case_alias(
    tmp_path: Path,
) -> None:
    journal = _create_journal(tmp_path)
    journal.checkpoint("Synthetic_Meeting_001", {"outcome": "success"})

    with pytest.raises(ValueError, match="duplicate checkpoint"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})


def test_transition_is_single_use_and_rejects_running_as_a_destination(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)

    with pytest.raises(ValueError, match="terminal"):
        journal.transition(RunState.RUNNING, failures=())

    journal.transition(RunState.COMPLETED, failures=())
    with pytest.raises(ValueError, match="cannot transition"):
        journal.transition(RunState.FAILED, failures=(RunFailure(code="worker_failed"),))


def test_transition_persists_failures_before_committing_terminal_record(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)
    failure = RunFailure(code="decoder_failed", meeting_id="synthetic_meeting_002")

    journal.transition(RunState.COMPLETED_WITH_FAILURES, failures=(failure,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert _read_json(run_directory / "failures.json") == [
        {"code": "decoder_failed", "meeting_id": "synthetic_meeting_002", "message": None}
    ]
    persisted = RunRecord.model_validate_json((run_directory / "run.json").read_bytes())
    assert persisted.status == "completed_with_failures"
    assert persisted.completed_at is not None


def test_failed_overwrite_restores_previous_run_record_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    real_replace = os.replace
    substituted = False

    def substitute_terminal_record(source: object, destination: object) -> None:
        nonlocal substituted
        if Path(destination).name == "run.json" and not substituted:
            source_path = Path(source)
            source_path.unlink()
            source_path.write_bytes(b"attacker-terminal-record")
            substituted = True
        real_replace(source, destination)

    monkeypatch.setattr(_RUN_STATE_REPLACE, substitute_terminal_record)

    with pytest.raises(ValueError, match="atomic write verification failed"):
        journal.transition(RunState.FAILED, failures=(RunFailure(code="worker_failed"),))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    restored = RunRecord.model_validate_json((run_directory / "run.json").read_bytes())
    assert substituted
    assert restored.status == "running"
    assert not (run_directory / "_COMPLETE").exists()
    assert list(run_directory.rglob("*.bak")) == []


def test_failed_restore_retains_previous_generation_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    real_replace = os.replace
    replace_calls = 0

    def fail_restore_verification(source: object, destination: object) -> None:
        nonlocal replace_calls
        if Path(destination).name == "run.json":
            replace_calls += 1
            if replace_calls == 1:
                source_path = Path(source)
                source_path.unlink()
                source_path.write_bytes(b"attacker-terminal-record")
        real_replace(source, destination)
        if Path(destination).name == "run.json" and replace_calls == 2:
            restored = Path(destination)
            restored.unlink()
            restored.write_bytes(b"restore-identity-failure")

    monkeypatch.setattr(_RUN_STATE_REPLACE, fail_restore_verification)

    with pytest.raises(ValueError, match="atomic write verification failed"):
        journal.transition(RunState.FAILED, failures=(RunFailure(code="worker_failed"),))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert replace_calls == 2
    assert list(run_directory.rglob("*.bak")), "verified backup must remain recoverable"
    assert not (run_directory / "_COMPLETE").exists()


def test_backup_parent_swap_before_open_writes_no_canary_to_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    run_record = run_directory / "run.json"
    private_canary = "PRIVATE_BACKUP_PARENT_SWAP_CANARY"
    run_record.write_bytes(private_canary.encode())
    replacement = run_directory.parent / "synthetic_run_001_replacement"
    real_open = open
    swapped = False

    def swap_backup_parent(file: object, mode: str = "r", *args: object, **kwargs: object):
        nonlocal swapped
        candidate = Path(file)
        if not swapped and mode == "xb" and candidate.name.endswith(".bak"):
            run_directory.rename(replacement)
            run_directory.mkdir()
            swapped = True
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", swap_backup_parent)

    with pytest.raises(ValueError, match="changed|atomic write failed|backup verification failed"):
        journal.transition(RunState.FAILED, failures=(RunFailure(code="worker_failed"),))

    assert swapped
    assert private_canary.encode() not in b"".join(
        path.read_bytes() for path in run_directory.rglob("*") if path.is_file()
    )
    assert list(run_directory.rglob("*.bak")) == []


def test_interrupted_transition_preserves_running_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    real_replace = os.replace

    def interrupt(source: object, destination: object) -> None:
        if Path(destination).name == "run.json":
            raise OSError("synthetic interruption")
        real_replace(source, destination)

    monkeypatch.setattr("vietmeet.evaluation.real_meeting.run_state.os.replace", interrupt)

    with pytest.raises(ValueError, match="atomic write failed"):
        journal.transition(RunState.FAILED, failures=(RunFailure(code="worker_failed"),))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert _read_json(run_directory / "run.json")["status"] == "running"
    assert not (run_directory / "_COMPLETE").exists()


@pytest.mark.parametrize(
    "state", [RunState.RUNNING, RunState.PARTIAL, RunState.FAILED, RunState.CANCELLED]
)
def test_finalize_refuses_non_success_states_without_writing_manifest(
    tmp_path: Path, state: RunState
) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/summary.json"), b"{}\n")
    if state is not RunState.RUNNING:
        journal.transition(state, failures=(RunFailure(code="synthetic_failure"),))

    with pytest.raises(ValueError, match="successful terminal"):
        journal.finalize((artifact,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert not (run_directory / "artifacts.json").exists()
    assert not (run_directory / "_COMPLETE").exists()


@pytest.mark.parametrize(
    ("state", "failures"),
    [
        (RunState.COMPLETED, ()),
        (
            RunState.COMPLETED_WITH_FAILURES,
            (RunFailure(code="meeting_failed", meeting_id="synthetic_meeting_002"),),
        ),
    ],
)
def test_finalize_accepts_success_states_and_writes_complete_last(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: RunState,
    failures: tuple[RunFailure, ...],
) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/summary.json"), b"{}\n")
    journal.transition(state, failures=failures)
    destinations: list[str] = []
    real_replace = os.replace

    def observe(source: object, destination: object) -> None:
        destinations.append(Path(destination).name)
        real_replace(source, destination)

    monkeypatch.setattr("vietmeet.evaluation.real_meeting.run_state.os.replace", observe)

    journal.finalize((artifact,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert _read_json(run_directory / "artifacts.json") == {
        "artifacts": [
            {
                "relative_path": "outputs/summary.json",
                "sha256": artifact.sha256,
                "size_bytes": 3,
            }
        ]
    }
    assert (run_directory / "_COMPLETE").read_bytes() == b""
    assert destinations[-1] == "_COMPLETE"


def test_finalize_detects_artifact_corruption_before_writing_manifest(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/summary.json"), b"{}\n")
    journal.transition(RunState.COMPLETED, failures=())
    (journal.location.root / "outputs" / "summary.json").write_bytes(b"corrupted\n")

    with pytest.raises(ValueError, match="artifact.*mismatch"):
        journal.finalize((artifact,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert not (run_directory / "artifacts.json").exists()
    assert not (run_directory / "_COMPLETE").exists()


def test_finalize_rechecks_artifacts_before_publishing_complete_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    artifact_path = PurePosixPath("outputs/summary.json")
    artifact = _artifact(journal.location, artifact_path, b"original\n")
    journal.transition(RunState.COMPLETED, failures=())
    real_atomic_write = run_state_module._atomic_write

    def mutate_after_manifest(location, relative_path, data, **kwargs):
        real_atomic_write(location, relative_path, data, **kwargs)
        if relative_path == PurePosixPath("runs/synthetic_run_001/artifacts.json"):
            location.resolve_output(artifact_path).write_bytes(b"mutated\n")

    monkeypatch.setattr(run_state_module, "_atomic_write", mutate_after_manifest)

    with pytest.raises(ValueError, match="artifact changed before completion"):
        journal.finalize((artifact,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert (run_directory / "artifacts.json").is_file()
    assert not (run_directory / "_COMPLETE").exists()


def test_finalize_rejects_duplicate_artifacts(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/summary.json"), b"{}\n")
    journal.transition(RunState.COMPLETED, failures=())

    with pytest.raises(ValueError, match="duplicate artifact"):
        journal.finalize((artifact, artifact))


def test_finalize_rejects_public_artifact_scope(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/public.json"), b"{}\n")
    public_artifact = ArtifactRecord(
        relative_path=artifact.relative_path,
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
        scope="public",
    )
    journal.transition(RunState.COMPLETED, failures=())

    with pytest.raises(ValueError, match="private artifact scope"):
        journal.finalize((public_artifact,))


@pytest.mark.parametrize("size_bytes", [True, 3.0, "3", -1])
def test_artifact_record_strictly_rejects_non_integer_or_negative_sizes(
    size_bytes: object,
) -> None:
    with pytest.raises((TypeError, ValueError), match="size_bytes"):
        ArtifactRecord(
            relative_path=PurePosixPath("outputs/summary.json"),
            sha256=f"sha256:{'1' * 64}",
            size_bytes=size_bytes,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "failure",
    [
        RunFailure(code="safe_code"),
        RunFailure(code="safe_code", meeting_id="synthetic_meeting_001", message="private detail"),
    ],
)
def test_run_failure_records_are_json_safe(failure: RunFailure) -> None:
    encoded = json.dumps(
        {"code": failure.code, "meeting_id": failure.meeting_id, "message": failure.message}
    )

    assert isinstance(encoded, str)


@pytest.mark.parametrize(
    ("code", "meeting_id", "message"),
    [
        ("SAFE_CODE", None, None),
        ("bad code", None, None),
        ("x" * 65, None, None),
        ("safe_code", "../escape", None),
    ],
)
def test_run_failure_rejects_unsafe_values(
    code: str, meeting_id: str | None, message: str | None
) -> None:
    with pytest.raises(ValueError):
        RunFailure(code=code, meeting_id=meeting_id, message=message)


@pytest.mark.parametrize(
    ("code", "meeting_id", "message"),
    [(b"safe_code", None, None), ("safe_code", 4, None), ("safe_code", None, b"detail")],
)
def test_run_failure_rejects_non_string_fields(
    code: object, meeting_id: object, message: object
) -> None:
    with pytest.raises(TypeError):
        RunFailure(code=code, meeting_id=meeting_id, message=message)  # type: ignore[arg-type]


def test_overlapping_checkpoints_serialize_duplicate_detection(tmp_path: Path) -> None:
    journal = _create_journal(tmp_path)

    def checkpoint() -> str:
        try:
            journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})
        except ValueError as error:
            return str(error)
        return "success"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: checkpoint(), range(2)))

    assert sorted(outcomes) == ["duplicate checkpoint for meeting", "success"]


def test_interrupted_complete_marker_leaves_finalized_manifest_but_no_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    artifact = _artifact(journal.location, PurePosixPath("outputs/summary.json"), b"{}\n")
    journal.transition(RunState.COMPLETED, failures=())
    real_replace = os.replace

    def interrupt(source: object, destination: object) -> None:
        if Path(destination).name == "_COMPLETE":
            raise OSError("synthetic interruption")
        real_replace(source, destination)

    monkeypatch.setattr("vietmeet.evaluation.real_meeting.run_state.os.replace", interrupt)

    with pytest.raises(ValueError, match="atomic write failed"):
        journal.finalize((artifact,))

    run_directory = journal.location.root / "runs" / "synthetic_run_001"
    assert (run_directory / "artifacts.json").is_file()
    assert not (run_directory / "_COMPLETE").exists()


def test_checkpoint_revalidates_parent_immediately_before_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    checkpoint_path = PurePosixPath("runs/synthetic_run_001/checkpoints/synthetic_meeting_001.json")
    real_resolve_output = type(journal.location).resolve_output
    target_calls = 0

    def replace_parent(location, relative_path: PurePosixPath):
        nonlocal target_calls
        if relative_path == checkpoint_path:
            target_calls += 1
            if target_calls == 2:
                parent = location.root / "runs" / "synthetic_run_001" / "checkpoints"
                parent.rename(parent.with_name("checkpoints_old"))
                parent.mkdir()
        return real_resolve_output(location, relative_path)

    monkeypatch.setattr(type(journal.location), "resolve_output", replace_parent)

    with pytest.raises(ValueError, match="directory changed"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})

    assert not (journal.location.root / checkpoint_path).exists()
    assert list(journal.location.root.rglob("*.tmp")) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows path case aliases only")
def test_checkpoint_parent_replacement_cannot_hide_behind_windows_case_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    checkpoint_path = PurePosixPath("runs/synthetic_run_001/checkpoints/synthetic_meeting_001.json")
    aliased_path = PurePosixPath("Runs/Synthetic_Run_001/Checkpoints/synthetic_meeting_001.json")
    real_resolve_output = type(journal.location).resolve_output
    target_calls = 0

    def replace_parent(location, relative_path: PurePosixPath):
        nonlocal target_calls
        if relative_path == checkpoint_path:
            target_calls += 1
            if target_calls == 2:
                parent = location.root / "runs" / "synthetic_run_001" / "checkpoints"
                parent.rename(parent.with_name("checkpoints_old"))
                parent.mkdir()
                return real_resolve_output(location, aliased_path)
        return real_resolve_output(location, relative_path)

    monkeypatch.setattr(type(journal.location), "resolve_output", replace_parent)

    with pytest.raises(ValueError, match="directory changed"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})

    assert not (journal.location.root / checkpoint_path).exists()
    assert list(journal.location.root.rglob("*.tmp")) == []


def test_checkpoint_revalidates_root_immediately_before_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _create_journal(tmp_path)
    checkpoint_path = PurePosixPath("runs/synthetic_run_001/checkpoints/synthetic_meeting_001.json")
    real_resolve_output = type(journal.location).resolve_output
    target_calls = 0

    def replace_root(location, relative_path: PurePosixPath):
        nonlocal target_calls
        if relative_path == checkpoint_path:
            target_calls += 1
            if target_calls == 2:
                location.root.rename(tmp_path / "private_old")
                location.root.mkdir()
        return real_resolve_output(location, relative_path)

    monkeypatch.setattr(type(journal.location), "resolve_output", replace_root)

    with pytest.raises(ValueError, match="root changed"):
        journal.checkpoint("synthetic_meeting_001", {"outcome": "success"})

    assert not (journal.location.root / checkpoint_path).exists()
    assert list((tmp_path / "private_old").rglob("*.tmp")) == []


def test_atomic_write_revalidates_after_backup_before_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A root swap after backup must fail before the staged private bytes are replaced."""
    location = _location(tmp_path)
    relative = PurePosixPath("reports/private.json")
    location.create_output_directory(PurePosixPath("reports"))
    run_state_module._atomic_write(location, relative, b"original-private-bytes")
    original_backup = run_state_module._backup_existing_target

    def swap_after_backup(*args, **kwargs):
        previous = original_backup(*args, **kwargs)
        location.root.rename(tmp_path / "private_old")
        location.root.mkdir()
        return previous

    monkeypatch.setattr(run_state_module, "_backup_existing_target", swap_after_backup)

    with pytest.raises(ValueError, match="root changed"):
        run_state_module._atomic_write(location, relative, b"replacement-private-bytes")

    assert (tmp_path / "private_old" / relative).read_bytes() == b"original-private-bytes"
    assert not (location.root / relative).exists()
