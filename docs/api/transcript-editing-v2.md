# Transcript Editing V2 API Contract

Status: accepted contract, implementation pending database revision history.

This contract extends the current single-segment text PATCH with atomic timestamp,
split, merge, and undo operations. The existing endpoint remains supported during
the migration.

## Endpoint

`POST /api/v1/meetings/{meeting_id}/transcript/edits`

Every request includes `expected_revision`. The server applies all operations in
one transaction. A client working on an old revision receives `409
transcript_revision_conflict` and must reload before retrying.

```json
{
  "expected_revision": 4,
  "operations": [
    {
      "operation": "update_segment",
      "segment_id": "uuid",
      "text": "Nội dung đã sửa",
      "start_time": 10.2,
      "end_time": 14.8
    }
  ]
}
```

Supported operations:

- `update_segment`: change text, start time, end time, or a combination.
- `split_segment`: split inside the segment time range; optional left/right text.
- `merge_segments`: merge two or more unique, consecutive segments.
- `undo`: reverse one edit by its `edit_id`; undo itself creates a new revision.

Successful response:

```json
{
  "meeting_id": "uuid",
  "revision": 5,
  "edit_id": "uuid",
  "segments": [],
  "deleted_segment_ids": [],
  "can_undo": true
}
```

`segments` contains every created or changed segment. The client removes IDs in
`deleted_segment_ids`, inserts/updates returned segments, and records the new
revision without refetching the full transcript.

## Validation and errors

- `409 transcript_revision_conflict`: `expected_revision` is stale.
- `409 transcript_edit_not_undoable`: edit is not the latest reversible edit.
- `422 transcript_timeline_invalid`: timestamps overlap, leave the audio range,
  or have `end_time <= start_time`.
- `422 transcript_segments_not_consecutive`: merge selection has a gap.
- `404 meeting_not_found` or `transcript_segment_not_found`.
- Archived meetings remain editable; pending/processing meetings return `409
  transcript_not_ready`.

## Persistence required before activation

- Add `transcript_revision` to `meetings` with default `0`.
- Add append-only `transcript_edits` rows containing operation payload, inverse
  payload, base revision, resulting revision, and timestamp.
- Lock the meeting row while validating and applying a batch.
- Reindex `sequence_number` atomically after split/merge.
- Export always reads the latest committed revision.
