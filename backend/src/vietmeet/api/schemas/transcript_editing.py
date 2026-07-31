from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class UpdateSegmentOperation(BaseModel):
    operation: Literal["update_segment"]
    segment_id: UUID
    text: str | None = Field(default=None, max_length=10_000)
    start_time: float | None = Field(default=None, ge=0)
    end_time: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_update(self) -> "UpdateSegmentOperation":
        if self.text is None and self.start_time is None and self.end_time is None:
            raise ValueError("At least one editable field is required.")
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.end_time <= self.start_time
        ):
            raise ValueError("end_time must be greater than start_time.")
        return self


class SplitSegmentOperation(BaseModel):
    operation: Literal["split_segment"]
    segment_id: UUID
    split_time: float = Field(gt=0)
    left_text: str | None = Field(default=None, max_length=10_000)
    right_text: str | None = Field(default=None, max_length=10_000)


class MergeSegmentsOperation(BaseModel):
    operation: Literal["merge_segments"]
    segment_ids: list[UUID] = Field(min_length=2, max_length=100)
    text: str | None = Field(default=None, max_length=20_000)

    @model_validator(mode="after")
    def validate_unique_segments(self) -> "MergeSegmentsOperation":
        if len(set(self.segment_ids)) != len(self.segment_ids):
            raise ValueError("segment_ids must be unique.")
        return self


class UndoOperation(BaseModel):
    operation: Literal["undo"]
    edit_id: UUID


TranscriptEditOperation = Annotated[
    UpdateSegmentOperation
    | SplitSegmentOperation
    | MergeSegmentsOperation
    | UndoOperation,
    Field(discriminator="operation"),
]


class TranscriptEditBatchRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    operations: list[TranscriptEditOperation] = Field(min_length=1, max_length=50)


class TranscriptEditSegmentResponse(BaseModel):
    id: UUID
    sequence_number: int
    start_time: float
    end_time: float
    text: str
    original_text: str
    is_edited: bool
    updated_at: str


class TranscriptEditBatchResponse(BaseModel):
    meeting_id: UUID
    revision: int
    edit_id: UUID
    segments: list[TranscriptEditSegmentResponse]
    deleted_segment_ids: list[UUID]
    can_undo: bool
