"""Strict persisted records and configuration for the real-meeting benchmark."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Milliseconds = Annotated[int, Field(ge=0)]
PositiveMilliseconds = Annotated[int, Field(gt=0)]
Bytes = Annotated[int, Field(ge=0)]
Sha256 = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class StrictRecord(BaseModel):
    """Base class for records that are persisted in benchmark manifests."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class DatasetRecord(StrictRecord):
    schema_version: str
    dataset_version: str
    annotation_guideline_version: str
    normalizer_version: str
    privacy_classification: Literal["private"]
    frozen: bool
    frozen_at: datetime | None = None
    dataset_hash: Sha256 | None = None
    test_hash: Sha256 | None = None

    @model_validator(mode="after")
    def require_frozen_metadata(self) -> DatasetRecord:
        if self.frozen and (
            self.frozen_at is None or self.dataset_hash is None or self.test_hash is None
        ):
            raise ValueError("frozen datasets require frozen_at, dataset_hash, and test_hash")
        return self


class MeetingRecord(StrictRecord):
    meeting_id: str
    duration_ms: PositiveMilliseconds
    participant_count: Annotated[int, Field(ge=1)]
    participant_speaker_ids: tuple[str, ...] | None = None
    primary_capture: Literal[
        "room_mic", "lapel_mic", "conference_device", "phone", "mixed", "other"
    ]
    audio_bytes: Bytes
    canonical_audio_path: str
    canonical_audio_sha256: Sha256

    @model_validator(mode="after")
    def require_matching_participant_cardinality(self) -> MeetingRecord:
        if (
            self.participant_speaker_ids is not None
            and len(self.participant_speaker_ids) != self.participant_count
        ):
            raise ValueError("participant_count must match participant_speaker_ids")
        return self


class ExcerptRecord(StrictRecord):
    excerpt_id: str
    meeting_id: str
    start_ms: Milliseconds
    end_ms: Milliseconds
    split: Literal["dev", "frozen_test"]
    frozen: bool
    audio_sha256: Sha256
    annotation_state: Literal["draft", "double_annotated", "adjudicated"]
    annotation_path: Annotated[str, Field(min_length=1)]
    annotation_sha256: Sha256
    slice_labels: tuple[str, ...] = ()

    @model_validator(mode="after")
    def require_twenty_minute_duration(self) -> ExcerptRecord:
        if self.end_ms - self.start_ms != 1_200_000:
            raise ValueError("excerpts must be exactly 20 minutes")
        return self


class SpeakerRecord(StrictRecord):
    speaker_id: str
    meeting_id: str
    subject_key: str
    consent_reference: str


class SegmentRecord(StrictRecord):
    segment_id: str
    excerpt_id: str
    meeting_id: str
    speaker_id: str
    start_ms: Milliseconds
    end_ms: Milliseconds
    verbatim_text: str
    display_text: str
    normalized_text: str
    overlap_role: Literal["primary", "secondary", "none"]
    overlap_group_id: str | None = None
    overlap_rank: Annotated[int, Field(ge=0)] | None = None
    uncertainty: Literal["certain", "uncertain", "unscorable"]
    scorable: bool
    non_speech_event: str | None = None
    pii_flag: bool = False
    review_state: Literal["draft", "double_annotated", "adjudicated"]

    @model_validator(mode="after")
    def require_increasing_timestamps(self) -> SegmentRecord:
        if self.end_ms <= self.start_ms:
            raise ValueError("segment end_ms must be greater than start_ms")
        return self

    @property
    def is_scorable_speech(self) -> bool:
        """Return whether this interval participates in overlap ranking and scoring."""

        return bool(
            self.scorable
            and self.uncertainty != "unscorable"
            and self.non_speech_event is None
            and self.verbatim_text.strip().casefold() != "[unk]"
        )


class BenchmarkConfig(StrictRecord):
    schema_version: str
    dataset_id: str
    repetitions: Annotated[int, Field(ge=1)]
    warmup_runs: Annotated[int, Field(ge=0)]
    resource_sample_interval_ms: PositiveMilliseconds
    bootstrap_repetitions: Annotated[int, Field(ge=1)]
    bootstrap_seed: int
    overlap_window_ms: PositiveMilliseconds = 10_000
    chunk_duration_ms: PositiveMilliseconds = 300_000
    chunk_overlap_ms: Milliseconds = 5_000
    use_gpu: bool = False

    @model_validator(mode="after")
    def require_overlap_shorter_than_chunk(self) -> BenchmarkConfig:
        if self.chunk_overlap_ms >= self.chunk_duration_ms:
            raise ValueError("chunk_overlap_ms must be shorter than chunk_duration_ms")
        return self


class RunRecord(StrictRecord):
    run_id: str
    experiment_id: str
    dataset_hash: Sha256
    test_hash: Sha256
    config_hash: Sha256
    model_hash: Sha256
    status: Literal[
        "running",
        "completed",
        "completed_with_failures",
        "partial",
        "failed",
        "cancelled",
    ]
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def require_completion_time_for_terminal_status(self) -> RunRecord:
        if self.status != "running":
            if self.started_at is None or self.completed_at is None:
                raise ValueError("terminal runs require started_at and completed_at")
            if self.completed_at < self.started_at:
                raise ValueError("completed_at must be greater than or equal to started_at")
        return self


def write_config_schema(path: Path) -> None:
    """Write the canonical JSON Schema for :class:`BenchmarkConfig`."""

    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(
        BenchmarkConfig.model_json_schema(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    path.write_text(f"{serialized}\n", encoding="utf-8")
