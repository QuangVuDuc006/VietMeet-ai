from uuid import uuid4

import pytest
from pydantic import ValidationError

from vietmeet.api.schemas.transcript_editing import TranscriptEditBatchRequest


def test_contract_accepts_update_split_merge_and_undo_operations() -> None:
    first, second, edit_id = uuid4(), uuid4(), uuid4()
    request = TranscriptEditBatchRequest.model_validate(
        {
            "expected_revision": 4,
            "operations": [
                {"operation": "update_segment", "segment_id": first, "text": "Đã sửa"},
                {"operation": "split_segment", "segment_id": first, "split_time": 12.5},
                {"operation": "merge_segments", "segment_ids": [first, second]},
                {"operation": "undo", "edit_id": edit_id},
            ],
        }
    )

    assert request.expected_revision == 4
    assert [operation.operation for operation in request.operations] == [
        "update_segment",
        "split_segment",
        "merge_segments",
        "undo",
    ]


@pytest.mark.parametrize(
    "operation",
    [
        {"operation": "update_segment", "segment_id": str(uuid4())},
        {
            "operation": "update_segment",
            "segment_id": str(uuid4()),
            "start_time": 4,
            "end_time": 3,
        },
        {
            "operation": "merge_segments",
            "segment_ids": [str(uuid4())],
        },
    ],
)
def test_contract_rejects_unsafe_mutations(operation: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TranscriptEditBatchRequest.model_validate(
            {"expected_revision": 0, "operations": [operation]}
        )
