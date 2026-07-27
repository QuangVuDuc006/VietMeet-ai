from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from vietmeet.evaluation.real_meeting.schema import (
    BenchmarkConfig,
    DatasetRecord,
    ExcerptRecord,
    MeetingRecord,
    RunRecord,
    SegmentRecord,
    SpeakerRecord,
    write_config_schema,
)


def test_strict_records_accept_one_valid_instance_each(tmp_path) -> None:
    dataset = DatasetRecord(
        schema_version="real_meeting_v1",
        dataset_version="1.0.0",
        annotation_guideline_version="1.0.0",
        normalizer_version="1.0.0",
        privacy_classification="private",
        frozen=False,
    )
    meeting = MeetingRecord(
        meeting_id="synthetic_rm_meeting_001",
        duration_ms=1_800_000,
        participant_count=2,
        primary_capture="room_mic",
        audio_bytes=2_304_000,
        canonical_audio_path="audio/canonical/synthetic_rm_meeting_001.wav",
        canonical_audio_sha256="sha256:" + "a" * 64,
    )
    excerpt = ExcerptRecord(
        excerpt_id="synthetic_rm_excerpt_001",
        meeting_id=meeting.meeting_id,
        start_ms=0,
        end_ms=1_200_000,
        split="dev",
        frozen=False,
        audio_sha256="sha256:" + "b" * 64,
        annotation_state="adjudicated",
        annotation_path="annotations/synthetic_rm_excerpt_001.eaf",
        annotation_sha256="sha256:" + "1" * 64,
    )
    speaker = SpeakerRecord(
        speaker_id="synthetic_rm_speaker_001",
        meeting_id=meeting.meeting_id,
        subject_key="synthetic_subject_001",
        consent_reference="synthetic_consent_001",
    )
    segment = SegmentRecord(
        segment_id="synthetic_rm_segment_001",
        excerpt_id=excerpt.excerpt_id,
        meeting_id=meeting.meeting_id,
        speaker_id=speaker.speaker_id,
        start_ms=0,
        end_ms=1_000,
        verbatim_text="xin chao",
        display_text="xin chao",
        normalized_text="xin chao",
        overlap_role="primary",
        uncertainty="certain",
        scorable=True,
        review_state="adjudicated",
    )
    config = BenchmarkConfig(
        schema_version="real_meeting_v1",
        dataset_id="real_meeting_v1",
        repetitions=3,
        warmup_runs=1,
        resource_sample_interval_ms=100,
        bootstrap_repetitions=10_000,
        bootstrap_seed=7,
        overlap_window_ms=10_000,
    )
    run = RunRecord(
        run_id="synthetic_rm_run_001",
        experiment_id="synthetic_rm_experiment_001",
        dataset_hash="sha256:" + "c" * 64,
        test_hash="sha256:" + "d" * 64,
        config_hash="sha256:" + "e" * 64,
        model_hash="sha256:" + "f" * 64,
        status="running",
    )

    assert dataset.frozen is False
    assert meeting.duration_ms == 1_800_000
    assert excerpt.end_ms - excerpt.start_ms == 1_200_000
    assert speaker.consent_reference == "synthetic_consent_001"
    assert segment.overlap_role == "primary"
    assert config.bootstrap_repetitions == 10_000
    assert run.status == "running"

    schema_path = tmp_path / "real_meeting_v1.schema.json"
    write_config_schema(schema_path)
    assert schema_path.read_text(encoding="utf-8").endswith("\n")


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            DatasetRecord,
            {
                "schema_version": "real_meeting_v1",
                "dataset_version": "1.0.0",
                "annotation_guideline_version": "1.0.0",
                "normalizer_version": "1.0.0",
                "privacy_classification": "private",
                "frozen": False,
                "unexpected": True,
            },
        ),
        (
            ExcerptRecord,
            {
                "excerpt_id": "synthetic_rm_excerpt_001",
                "meeting_id": "synthetic_rm_meeting_001",
                "start_ms": 0,
                "end_ms": 1_200_000,
                "split": "training",
                "frozen": False,
                "audio_sha256": "sha256:" + "b" * 64,
                "annotation_state": "adjudicated",
                "annotation_path": "annotations/synthetic_rm_excerpt_001.eaf",
                "annotation_sha256": "sha256:" + "1" * 64,
            },
        ),
    ],
)
def test_strict_records_reject_unknown_fields_and_invalid_enums(model, payload) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_excerpt_requires_exactly_twenty_minutes() -> None:
    with pytest.raises(ValidationError):
        ExcerptRecord(
            excerpt_id="synthetic_rm_excerpt_001",
            meeting_id="synthetic_rm_meeting_001",
            start_ms=0,
            end_ms=1_199_999,
            split="dev",
            frozen=False,
            audio_sha256="sha256:" + "b" * 64,
            annotation_state="adjudicated",
            annotation_path="annotations/synthetic_rm_excerpt_001.eaf",
            annotation_sha256="sha256:" + "1" * 64,
        )


def test_excerpt_requires_annotation_provenance_and_state() -> None:
    with pytest.raises(ValidationError):
        ExcerptRecord(
            excerpt_id="synthetic_rm_excerpt_001",
            meeting_id="synthetic_rm_meeting_001",
            start_ms=0,
            end_ms=1_200_000,
            split="dev",
            frozen=False,
            audio_sha256="sha256:" + "b" * 64,
        )


@pytest.mark.parametrize("annotation_state", ["single_annotated", "private_state"])
def test_excerpt_rejects_unapproved_annotation_states(annotation_state: str) -> None:
    with pytest.raises(ValidationError):
        ExcerptRecord(
            excerpt_id="synthetic_rm_excerpt_001",
            meeting_id="synthetic_rm_meeting_001",
            start_ms=0,
            end_ms=1_200_000,
            split="dev",
            frozen=False,
            audio_sha256="sha256:" + "b" * 64,
            annotation_state=annotation_state,
            annotation_path="annotations/synthetic_rm_excerpt_001.eaf",
            annotation_sha256="sha256:" + "1" * 64,
        )


def test_meeting_requires_participant_cardinality_to_match_speakers() -> None:
    with pytest.raises(ValidationError):
        MeetingRecord(
            meeting_id="synthetic_rm_meeting_001",
            duration_ms=1_800_000,
            participant_count=1,
            participant_speaker_ids=("synthetic_rm_speaker_001", "synthetic_rm_speaker_002"),
            primary_capture="room_mic",
            audio_bytes=2_304_000,
            canonical_audio_path="audio/canonical/synthetic_rm_meeting_001.wav",
            canonical_audio_sha256="sha256:" + "a" * 64,
        )


def test_segment_requires_strictly_increasing_timestamps() -> None:
    with pytest.raises(ValidationError):
        SegmentRecord(
            segment_id="synthetic_rm_segment_001",
            excerpt_id="synthetic_rm_excerpt_001",
            meeting_id="synthetic_rm_meeting_001",
            speaker_id="synthetic_rm_speaker_001",
            start_ms=1_000,
            end_ms=1_000,
            verbatim_text="xin chao",
            display_text="xin chao",
            normalized_text="xin chao",
            overlap_role="primary",
            uncertainty="certain",
            scorable=True,
            review_state="adjudicated",
        )


def test_config_rejects_non_finite_numeric_values() -> None:
    with pytest.raises(ValidationError):
        BenchmarkConfig(
            schema_version="real_meeting_v1",
            dataset_id="real_meeting_v1",
            repetitions=3,
            warmup_runs=1,
            resource_sample_interval_ms=100,
            bootstrap_repetitions=10_000,
            bootstrap_seed=7,
            overlap_window_ms=float("inf"),
        )


def test_frozen_dataset_requires_dataset_and_test_hashes() -> None:
    with pytest.raises(ValidationError):
        DatasetRecord(
            schema_version="real_meeting_v1",
            dataset_version="1.0.0",
            annotation_guideline_version="1.0.0",
            normalizer_version="1.0.0",
            privacy_classification="private",
            frozen=True,
            frozen_at=datetime(2026, 7, 22, tzinfo=UTC),
        )


def test_chunk_overlap_must_be_shorter_than_chunk_duration() -> None:
    with pytest.raises(ValidationError):
        BenchmarkConfig(
            schema_version="real_meeting_v1",
            dataset_id="real_meeting_v1",
            repetitions=3,
            warmup_runs=1,
            resource_sample_interval_ms=100,
            bootstrap_repetitions=10_000,
            bootstrap_seed=7,
            chunk_duration_ms=5_000,
            chunk_overlap_ms=5_000,
        )


@pytest.mark.parametrize(
    ("started_at", "completed_at"),
    [
        (None, datetime(2026, 7, 22, 1, tzinfo=UTC)),
        (
            datetime(2026, 7, 22, 2, tzinfo=UTC),
            datetime(2026, 7, 22, 1, tzinfo=UTC),
        ),
    ],
)
def test_terminal_run_requires_ordered_start_and_completion_times(
    started_at: datetime | None, completed_at: datetime
) -> None:
    with pytest.raises(ValidationError):
        RunRecord(
            run_id="synthetic_rm_run_001",
            experiment_id="synthetic_rm_experiment_001",
            dataset_hash="sha256:" + "c" * 64,
            test_hash="sha256:" + "d" * 64,
            config_hash="sha256:" + "e" * 64,
            model_hash="sha256:" + "f" * 64,
            status="completed",
            started_at=started_at,
            completed_at=completed_at,
        )


def test_generated_config_schema_matches_checked_in_file(tmp_path: Path) -> None:
    generated_path = tmp_path / "real_meeting_v1.schema.json"
    write_config_schema(generated_path)
    checked_in_path = (
        Path(__file__).parents[2] / "benchmarks" / "configs" / "real_meeting_v1.schema.json"
    )

    assert generated_path.read_bytes() == checked_in_path.read_bytes()


def test_record_invariants_cannot_be_bypassed_after_construction() -> None:
    dataset = DatasetRecord(
        schema_version="real_meeting_v1",
        dataset_version="1.0.0",
        annotation_guideline_version="1.0.0",
        normalizer_version="1.0.0",
        privacy_classification="private",
        frozen=False,
    )

    with pytest.raises(ValidationError):
        dataset.frozen = True


def test_sha256_fields_require_labeled_digest() -> None:
    with pytest.raises(ValidationError):
        RunRecord(
            run_id="synthetic_rm_run_001",
            experiment_id="synthetic_rm_experiment_001",
            dataset_hash="a" * 64,
            test_hash="sha256:" + "b" * 64,
            config_hash="sha256:" + "c" * 64,
            model_hash="sha256:" + "d" * 64,
            status="running",
        )
