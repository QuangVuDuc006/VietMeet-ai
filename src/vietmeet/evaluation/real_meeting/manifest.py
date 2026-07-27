"""Loading and relational validation for private real-meeting bundles."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from vietmeet.evaluation.normalization import normalize_punctuation
from vietmeet.evaluation.real_meeting.hashing import (
    DatasetClosure,
    canonical_json_bytes,
    sha256_bytes,
)
from vietmeet.evaluation.real_meeting.privacy import ConsentRegistry, ValidatedPrivateLocation
from vietmeet.evaluation.real_meeting.schema import (
    DatasetRecord,
    ExcerptRecord,
    MeetingRecord,
    SegmentRecord,
    SpeakerRecord,
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_NORMALIZER_VERSION = "task6-v1"
_MANIFEST_PATHS = {
    "meetings": PurePosixPath("manifests/meetings.jsonl"),
    "excerpts": PurePosixPath("manifests/excerpts.jsonl"),
    "speakers": PurePosixPath("manifests/speakers.jsonl"),
    "segments": PurePosixPath("manifests/segments.jsonl"),
}
_MANIFEST_RELATIVE_PATHS = tuple(_MANIFEST_PATHS.values())
_Model = TypeVar("_Model", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    record_id: str | None
    message: str


@dataclass(frozen=True, slots=True)
class RealMeetingBundle:
    location: ValidatedPrivateLocation
    dataset: DatasetRecord
    meetings: tuple[MeetingRecord, ...]
    excerpts: tuple[ExcerptRecord, ...]
    speakers: tuple[SpeakerRecord, ...]
    segments: tuple[SegmentRecord, ...]
    validation_time: datetime = field(default_factory=lambda: datetime.now(UTC))


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key in private manifest")
        result[key] = value
    return result


def _preflight_json(text: str, *, require_object: bool = True) -> object:
    try:
        value = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except json.JSONDecodeError:
        raise ValueError("private manifest contains malformed JSON") from None
    if require_object and not isinstance(value, dict):
        raise ValueError("private manifest record must be a JSON object")
    return value


def _load_json_model(
    location: ValidatedPrivateLocation, path: PurePosixPath, model: type[_Model], label: str
) -> _Model:
    try:
        text = location.read_text(path)
    except ValueError:
        raise ValueError(f"{label} could not be read") from None
    _preflight_json(text)
    try:
        return model.model_validate_json(text, strict=True)
    except ValidationError:
        raise ValueError(f"{label} does not match its strict schema") from None


def _load_jsonl_models(
    location: ValidatedPrivateLocation, path: PurePosixPath, model: type[_Model], label: str
) -> tuple[_Model, ...]:
    try:
        text = location.read_text(path)
    except ValueError:
        raise ValueError(f"{label} could not be read") from None
    if not text:
        raise ValueError(f"{label} must contain at least one JSONL record")
    lines = text[:-1].split("\n") if text.endswith("\n") else text.split("\n")
    if any(not line.strip() for line in lines):
        raise ValueError(f"{label} contains a blank JSONL line")
    records: list[_Model] = []
    for line in lines:
        _preflight_json(line)
        try:
            records.append(model.model_validate_json(line, strict=True))
        except ValidationError:
            raise ValueError(f"{label} contains a record outside its strict schema") from None
    return tuple(records)


def load_bundle(location: ValidatedPrivateLocation) -> RealMeetingBundle:
    """Load the fixed bundle layout using only a validated private capability."""

    dataset = _load_json_model(
        location, PurePosixPath("dataset.json"), DatasetRecord, "dataset descriptor"
    )
    meetings = _load_jsonl_models(
        location, _MANIFEST_PATHS["meetings"], MeetingRecord, "meetings manifest"
    )
    excerpts = _load_jsonl_models(
        location, _MANIFEST_PATHS["excerpts"], ExcerptRecord, "excerpts manifest"
    )
    speakers = _load_jsonl_models(
        location, _MANIFEST_PATHS["speakers"], SpeakerRecord, "speakers manifest"
    )
    segments = _load_jsonl_models(
        location, _MANIFEST_PATHS["segments"], SegmentRecord, "segments manifest"
    )
    return RealMeetingBundle(location, dataset, meetings, excerpts, speakers, segments)


def _safe_record_id(value: str | None) -> str | None:
    return value if value is not None and _SAFE_ID.fullmatch(value) else None


def _issue(code: str, record_id: str | None, message: str) -> ValidationIssue:
    return ValidationIssue(code, _safe_record_id(record_id), message)


def _duplicates(records: Iterable[object], attribute: str, code: str) -> list[ValidationIssue]:
    seen: set[str] = set()
    issues: list[ValidationIssue] = []
    for record in records:
        value = getattr(record, attribute)
        if value in seen:
            issues.append(_issue(code, value, "A record identifier is duplicated."))
        seen.add(value)
    return issues


def validate_bundle(
    bundle: RealMeetingBundle,
    consent_registry: ConsentRegistry,
    *,
    verify_files: bool = True,
) -> tuple[ValidationIssue, ...]:
    """Collect independent data issues while failing closed at consent and file boundaries."""

    if bundle.validation_time.tzinfo is None or bundle.validation_time.utcoffset() is None:
        raise ValueError("bundle validation time must be timezone-aware")

    issues: list[ValidationIssue] = []
    issues.extend(_duplicates(bundle.meetings, "meeting_id", "duplicate_meeting_id"))
    issues.extend(_duplicates(bundle.excerpts, "excerpt_id", "duplicate_excerpt_id"))
    issues.extend(_duplicates(bundle.speakers, "speaker_id", "duplicate_speaker_id"))
    issues.extend(_duplicates(bundle.segments, "segment_id", "duplicate_segment_id"))

    meetings = {record.meeting_id: record for record in bundle.meetings}
    excerpts = {record.excerpt_id: record for record in bundle.excerpts}
    speakers = {record.speaker_id: record for record in bundle.speakers}
    speakers_by_meeting: dict[str, list[SpeakerRecord]] = defaultdict(list)
    for speaker in bundle.speakers:
        speakers_by_meeting[speaker.meeting_id].append(speaker)

    if bundle.dataset.normalizer_version != _NORMALIZER_VERSION:
        issues.append(
            _issue(
                "unsupported_normalizer_version",
                None,
                "Dataset normalizer version is not supported by this benchmark.",
            )
        )

    for excerpt in bundle.excerpts:
        meeting = meetings.get(excerpt.meeting_id)
        if meeting is None:
            issues.append(
                _issue(
                    "excerpt_meeting_missing",
                    excerpt.excerpt_id,
                    "Excerpt references an unknown meeting.",
                )
            )
            continue
        if excerpt.end_ms > meeting.duration_ms:
            issues.append(
                _issue(
                    "excerpt_outside_meeting",
                    excerpt.excerpt_id,
                    "Excerpt timestamps exceed its meeting bounds.",
                )
            )
        if excerpt.audio_sha256 != meeting.canonical_audio_sha256:
            issues.append(
                _issue(
                    "excerpt_checksum_mismatch",
                    excerpt.excerpt_id,
                    "Excerpt checksum reference does not match canonical meeting audio.",
                )
            )
        if excerpt.split == "frozen_test" and not excerpt.frozen:
            issues.append(
                _issue(
                    "frozen_test_excerpt_not_frozen",
                    excerpt.excerpt_id,
                    "Frozen-test excerpt is not marked frozen.",
                )
            )

    issues.extend(_same_meeting_excerpt_overlap_issues(bundle.excerpts))
    issues.extend(_annotation_reuse_issues(bundle.excerpts))

    for speaker in bundle.speakers:
        if speaker.meeting_id not in meetings:
            issues.append(
                _issue(
                    "speaker_meeting_missing",
                    speaker.speaker_id,
                    "Speaker references an unknown meeting.",
                )
            )

    for meeting in bundle.meetings:
        actual_ids = {speaker.speaker_id for speaker in speakers_by_meeting[meeting.meeting_id]}
        if len(actual_ids) != meeting.participant_count:
            issues.append(
                _issue(
                    "participant_count_mismatch",
                    meeting.meeting_id,
                    "Meeting participant count does not match speaker records.",
                )
            )

        if (
            meeting.participant_speaker_ids is not None
            and set(meeting.participant_speaker_ids) != actual_ids
        ):
            issues.append(
                _issue(
                    "participant_membership_mismatch",
                    meeting.meeting_id,
                    "Meeting participant membership does not match speaker records.",
                )
            )

    issues.extend(_canonical_audio_reuse_issues(bundle.meetings))

    for segment in bundle.segments:
        excerpt = excerpts.get(segment.excerpt_id)
        speaker = speakers.get(segment.speaker_id)
        if excerpt is None:
            issues.append(
                _issue(
                    "segment_excerpt_missing",
                    segment.segment_id,
                    "Segment references an unknown excerpt.",
                )
            )
        else:
            if segment.meeting_id != excerpt.meeting_id:
                issues.append(
                    _issue(
                        "segment_meeting_mismatch",
                        segment.segment_id,
                        "Segment and excerpt meeting identifiers differ.",
                    )
                )
            if segment.start_ms < excerpt.start_ms or segment.end_ms > excerpt.end_ms:
                issues.append(
                    _issue(
                        "segment_outside_excerpt",
                        segment.segment_id,
                        "Segment timestamps exceed excerpt bounds.",
                    )
                )
        if speaker is None:
            issues.append(
                _issue(
                    "segment_speaker_missing",
                    segment.segment_id,
                    "Segment references an unknown speaker.",
                )
            )
        elif speaker.meeting_id != segment.meeting_id:
            issues.append(
                _issue(
                    "segment_speaker_meeting_mismatch",
                    segment.segment_id,
                    "Segment and speaker meeting identifiers differ.",
                )
            )
        if normalize_punctuation(segment.verbatim_text) != segment.normalized_text:
            issues.append(
                _issue(
                    "normalization_mismatch",
                    segment.segment_id,
                    "Stored normalized text differs from Task 6 regeneration.",
                )
            )
        issues.extend(_validate_overlap_fields(segment))

    issues.extend(_same_speaker_overlap_issues(bundle.segments))
    issues.extend(_overlap_group_issues(bundle.segments))
    issues.extend(_leakage_issues(bundle, speakers_by_meeting))
    issues.extend(_quota_issues(bundle, meetings))

    consent_issues: list[ValidationIssue] = []
    for speaker in bundle.speakers:
        decision = consent_registry.verify(
            speaker.consent_reference, "benchmark", bundle.validation_time
        )
        if not decision.allowed:
            consent_issues.append(_issue(decision.code, speaker.speaker_id, decision.message))
    if consent_issues:
        return tuple([*issues, *consent_issues])

    if not verify_files:
        return tuple(issues)

    required_files: list[tuple[str, str | None, PurePosixPath]] = [
        ("manifest", None, path) for path in _MANIFEST_RELATIVE_PATHS
    ]
    required_files.extend(
        ("audio", meeting.meeting_id, PurePosixPath(meeting.canonical_audio_path))
        for meeting in bundle.meetings
    )
    required_files.extend(
        ("annotation", excerpt.excerpt_id, PurePosixPath(excerpt.annotation_path))
        for excerpt in bundle.excerpts
    )
    resolved_files: list[tuple[str, str | None, PurePosixPath]] = []
    boundary_violation = False
    for kind, record_id, relative_path in required_files:
        try:
            bundle.location.resolve_input(relative_path)
        except FileNotFoundError:
            code = f"{kind}_file_missing"
            if kind == "manifest":
                code = "manifest_file_missing"
            issues.append(
                _issue(
                    code,
                    record_id,
                    "A required private bundle file is missing.",
                )
            )
            continue
        except (TypeError, ValueError):
            boundary_violation = True
            code = f"unsafe_{kind}_path"
            issues.append(
                _issue(
                    code,
                    record_id,
                    "A required private bundle path violates confinement.",
                )
            )
            continue
        resolved_files.append((kind, record_id, relative_path))

    if boundary_violation:
        return tuple(issues)

    file_bytes: dict[PurePosixPath, bytes] = {}
    for _kind, record_id, relative_path in resolved_files:
        if relative_path in file_bytes:
            continue
        try:
            data = bundle.location.read_bytes(relative_path)
        except ValueError:
            issues.append(
                _issue(
                    "private_file_read_failed",
                    record_id,
                    "A required private bundle file could not be read safely.",
                )
            )
            continue
        file_bytes[relative_path] = data

    for meeting in bundle.meetings:
        relative_path = PurePosixPath(meeting.canonical_audio_path)
        data = file_bytes.get(relative_path)
        if data is None:
            continue
        if len(data) != meeting.audio_bytes:
            issues.append(
                _issue(
                    "audio_size_mismatch",
                    meeting.meeting_id,
                    "Canonical audio byte length does not match its manifest.",
                )
            )
        if sha256_bytes(data) != meeting.canonical_audio_sha256:
            issues.append(
                _issue(
                    "audio_checksum_mismatch",
                    meeting.meeting_id,
                    "Canonical audio checksum does not match exact file bytes.",
                )
            )

    for excerpt in bundle.excerpts:
        relative_path = PurePosixPath(excerpt.annotation_path)
        data = file_bytes.get(relative_path)
        if data is None:
            continue
        if sha256_bytes(data) != excerpt.annotation_sha256:
            issues.append(
                _issue(
                    "annotation_checksum_mismatch",
                    excerpt.excerpt_id,
                    "Annotation checksum does not match exact EAF bytes.",
                )
            )

    if bundle.dataset.dataset_hash is not None or bundle.dataset.test_hash is not None:
        dataset_closure = _dataset_closure(bundle)
        test_closure = _test_closure(bundle)
        if bundle.dataset.dataset_hash != _hash_closure(
            bundle.dataset, dataset_closure, file_bytes, "dataset"
        ):
            issues.append(
                _issue(
                    "dataset_hash_mismatch",
                    None,
                    "Embedded dataset hash does not match the validated closure.",
                )
            )
        if bundle.dataset.test_hash != _hash_closure(
            bundle.dataset, test_closure, file_bytes, "frozen_test"
        ):
            issues.append(
                _issue(
                    "test_hash_mismatch",
                    None,
                    "Embedded test hash does not match the frozen-test closure.",
                )
            )
    return tuple(issues)


def _validate_overlap_fields(segment: SegmentRecord) -> list[ValidationIssue]:
    if not segment.is_scorable_speech:
        if (
            segment.overlap_role != "none"
            or segment.overlap_group_id is not None
            or segment.overlap_rank is not None
        ):
            return [
                _issue(
                    "invalid_overlap_metadata",
                    segment.segment_id,
                    "A non-scorable interval has speech overlap metadata.",
                )
            ]
        return []
    if segment.overlap_role == "primary" and segment.overlap_rank != 0:
        return [
            _issue(
                "overlap_rank_role_mismatch",
                segment.segment_id,
                "Overlap rank zero is reserved for the primary role.",
            )
        ]
    if segment.overlap_role == "secondary" and (
        segment.overlap_rank is None or segment.overlap_rank == 0
    ):
        return [
            _issue(
                "overlap_rank_role_mismatch",
                segment.segment_id,
                "Overlap rank zero is reserved for the primary role.",
            )
        ]
    if segment.overlap_role == "none" and (
        segment.overlap_group_id is not None or segment.overlap_rank is not None
    ):
        return [
            _issue(
                "invalid_overlap_metadata",
                segment.segment_id,
                "Non-overlap segment has overlap metadata.",
            )
        ]
    if segment.overlap_role != "none" and segment.overlap_group_id is None:
        return [
            _issue(
                "invalid_overlap_metadata",
                segment.segment_id,
                "Overlap segment is missing its group identifier.",
            )
        ]
    return []


def _same_meeting_excerpt_overlap_issues(
    excerpts: Sequence[ExcerptRecord],
) -> list[ValidationIssue]:
    grouped: dict[str, list[ExcerptRecord]] = defaultdict(list)
    for excerpt in excerpts:
        grouped[excerpt.meeting_id].append(excerpt)
    issues: list[ValidationIssue] = []
    for records in grouped.values():
        ordered = sorted(records, key=lambda item: (item.start_ms, item.end_ms, item.excerpt_id))
        previous: ExcerptRecord | None = None
        for excerpt in ordered:
            if previous is not None and excerpt.start_ms < previous.end_ms:
                issues.append(
                    _issue(
                        "same_meeting_excerpt_overlap",
                        excerpt.excerpt_id,
                        "Excerpts from one meeting overlap in time.",
                    )
                )
            if previous is None or excerpt.end_ms > previous.end_ms:
                previous = excerpt
    return issues


def _annotation_reuse_issues(excerpts: Sequence[ExcerptRecord]) -> list[ValidationIssue]:
    path_owners: dict[str, str] = {}
    checksum_owners: dict[str, str] = {}
    issues: list[ValidationIssue] = []
    for excerpt in excerpts:
        path_owner = path_owners.setdefault(excerpt.annotation_path, excerpt.excerpt_id)
        if path_owner != excerpt.excerpt_id:
            issues.append(
                _issue(
                    "annotation_path_reused",
                    excerpt.excerpt_id,
                    "Annotation path is reused by another excerpt.",
                )
            )
        checksum_owner = checksum_owners.setdefault(excerpt.annotation_sha256, excerpt.excerpt_id)
        if checksum_owner != excerpt.excerpt_id:
            issues.append(
                _issue(
                    "annotation_checksum_reused",
                    excerpt.excerpt_id,
                    "Annotation checksum is reused by another excerpt.",
                )
            )
    return issues


def _canonical_audio_reuse_issues(
    meetings: Sequence[MeetingRecord],
) -> list[ValidationIssue]:
    path_owners: dict[str, str] = {}
    checksum_owners: dict[str, str] = {}
    issues: list[ValidationIssue] = []
    for meeting in meetings:
        path_owner = path_owners.setdefault(meeting.canonical_audio_path, meeting.meeting_id)
        if path_owner != meeting.meeting_id:
            issues.append(
                _issue(
                    "canonical_audio_path_reused",
                    meeting.meeting_id,
                    "Canonical audio path is reused by another meeting.",
                )
            )
        checksum_owner = checksum_owners.setdefault(
            meeting.canonical_audio_sha256, meeting.meeting_id
        )
        if checksum_owner != meeting.meeting_id:
            issues.append(
                _issue(
                    "canonical_audio_checksum_reused",
                    meeting.meeting_id,
                    "Canonical audio checksum is reused by another meeting.",
                )
            )
    return issues


def _overlap_group_issues(segments: Sequence[SegmentRecord]) -> list[ValidationIssue]:
    eligible_segments = [segment for segment in segments if segment.is_scorable_speech]
    overlap_segments = [segment for segment in eligible_segments if segment.overlap_role != "none"]
    grouped: dict[str, list[SegmentRecord]] = defaultdict(list)
    for segment in overlap_segments:
        if segment.overlap_group_id is not None:
            grouped[segment.overlap_group_id].append(segment)
    issues: list[ValidationIssue] = []
    for _group_id, members in grouped.items():
        if not members:
            continue
        if len({(member.meeting_id, member.excerpt_id) for member in members}) != 1:
            issues.append(
                _issue(
                    "overlap_group_scope_mismatch",
                    None,
                    "Overlap group spans multiple meeting or excerpt scopes.",
                )
            )
        if any(member.overlap_rank is None for member in members):
            continue
        ranks = sorted(member.overlap_rank for member in members)
        if 0 not in ranks:
            issues.append(
                _issue("overlap_group_rank_zero", None, "Overlap group has no rank-zero primary.")
            )
        if len(set(ranks)) != len(ranks) or ranks != list(range(len(ranks))):
            issues.append(
                _issue(
                    "overlap_group_ranks",
                    None,
                    "Overlap group ranks are not contiguous and unique.",
                )
            )
        ordered = sorted(
            members,
            key=lambda member: (
                member.start_ms,
                -(member.end_ms - member.start_ms),
                member.speaker_id,
            ),
        )
        if [member.overlap_rank for member in ordered] != list(range(len(ordered))):
            issues.append(
                _issue(
                    "overlap_group_order", None, "Overlap group rank order is not deterministic."
                )
            )
        if sum(member.overlap_role == "primary" for member in members) != 1:
            issues.append(
                _issue(
                    "overlap_group_primary", None, "Overlap group must have exactly one primary."
                )
            )
        if max(member.start_ms for member in members) >= min(member.end_ms for member in members):
            issues.append(
                _issue(
                    "overlap_group_region", None, "Overlap group has no common overlapping region."
                )
            )

    # Any cross-speaker overlapping region needs one shared deterministic group.
    for index, first in enumerate(eligible_segments):
        for second in eligible_segments[index + 1 :]:
            if first.meeting_id != second.meeting_id or first.excerpt_id != second.excerpt_id:
                continue
            if first.speaker_id == second.speaker_id:
                continue
            if first.start_ms < second.end_ms and second.start_ms < first.end_ms:
                if first.overlap_role == "none" or second.overlap_role == "none":
                    issues.append(
                        _issue(
                            "overlap_group_missing",
                            None,
                            "Overlapping speakers are missing shared group metadata.",
                        )
                    )
                elif first.overlap_group_id != second.overlap_group_id:
                    issues.append(
                        _issue(
                            "overlap_group_inconsistent",
                            None,
                            "Overlapping segments do not share one group identifier.",
                        )
                    )
    return issues


def _same_speaker_overlap_issues(segments: Sequence[SegmentRecord]) -> list[ValidationIssue]:
    grouped: dict[tuple[str, str], list[SegmentRecord]] = defaultdict(list)
    for segment in segments:
        grouped[(segment.meeting_id, segment.speaker_id)].append(segment)
    issues: list[ValidationIssue] = []
    for records in grouped.values():
        ordered = sorted(records, key=lambda item: (item.start_ms, item.end_ms, item.segment_id))
        previous_end = -1
        for segment in ordered:
            if segment.start_ms < previous_end:
                issues.append(
                    _issue(
                        "same_speaker_overlap",
                        segment.segment_id,
                        "A speaker has overlapping segment intervals.",
                    )
                )
            previous_end = max(previous_end, segment.end_ms)
    return issues


def _leakage_issues(
    bundle: RealMeetingBundle, speakers_by_meeting: dict[str, list[SpeakerRecord]]
) -> list[ValidationIssue]:
    meeting_splits: dict[str, set[str]] = defaultdict(set)
    for excerpt in bundle.excerpts:
        meeting_splits[excerpt.meeting_id].add(excerpt.split)
    issues = [
        _issue(
            "meeting_split_leakage",
            meeting_id,
            "A meeting appears in development and frozen-test splits.",
        )
        for meeting_id, splits in meeting_splits.items()
        if len(splits) > 1
    ]
    subject_splits: dict[str, set[str]] = defaultdict(set)
    for meeting_id, split_values in meeting_splits.items():
        for speaker in speakers_by_meeting.get(meeting_id, []):
            subject_splits[speaker.subject_key].update(split_values)
    for splits in subject_splits.values():
        if len(splits) > 1:
            issues.append(
                _issue(
                    "subject_split_leakage",
                    None,
                    "An opaque subject occurs across development and frozen-test splits.",
                )
            )
    return issues


def _union_duration(intervals: Iterable[tuple[int, int]]) -> int:
    ordered = sorted(intervals)
    total = 0
    active_start: int | None = None
    active_end = 0
    for start, end in ordered:
        if active_start is None:
            active_start, active_end = start, end
        elif start > active_end:
            total += active_end - active_start
            active_start, active_end = start, end
        else:
            active_end = max(active_end, end)
    if active_start is not None:
        total += active_end - active_start
    return total


def _quota_issues(
    bundle: RealMeetingBundle, meetings: dict[str, MeetingRecord]
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    total = sum(excerpt.end_ms - excerpt.start_ms for excerpt in bundle.excerpts)
    dev = sum(
        excerpt.end_ms - excerpt.start_ms for excerpt in bundle.excerpts if excerpt.split == "dev"
    )
    test = total - dev
    if total != 360 * 60_000:
        issues.append(_issue("quota_total_duration", None, "Gold duration must equal 360 minutes."))
    if dev != 120 * 60_000:
        issues.append(
            _issue("quota_dev_duration", None, "Development duration must equal 120 minutes.")
        )
    if test != 240 * 60_000:
        issues.append(
            _issue(
                "quota_frozen_test_duration",
                None,
                "Frozen-test duration must equal 240 minutes.",
            )
        )
    if len({speaker.subject_key for speaker in bundle.speakers}) < 18:
        issues.append(
            _issue("quota_unique_subjects", None, "Dataset must contain at least 18 subjects.")
        )

    unscorable_test: dict[str, list[tuple[int, int]]] = defaultdict(list)
    excerpt_map = {excerpt.excerpt_id: excerpt for excerpt in bundle.excerpts}
    double_duration = sum(
        excerpt.end_ms - excerpt.start_ms
        for excerpt in bundle.excerpts
        if excerpt.annotation_state in {"double_annotated", "adjudicated"}
    )
    for segment in bundle.segments:
        excerpt = excerpt_map.get(segment.excerpt_id)
        if excerpt is not None and excerpt.split == "frozen_test" and not segment.scorable:
            unscorable_test[segment.excerpt_id].append((segment.start_ms, segment.end_ms))
    if double_duration < 90 * 60_000:
        issues.append(
            _issue(
                "quota_double_annotated_duration",
                None,
                "Double-annotated duration must be at least 90 minutes.",
            )
        )
    unscorable_duration = sum(_union_duration(values) for values in unscorable_test.values())
    if test > 0 and unscorable_duration > test * 0.05:
        issues.append(
            _issue(
                "quota_unscorable_frozen_test",
                None,
                "Unscorable frozen-test duration exceeds five percent.",
            )
        )

    bucket_duration = {"2": 0, "3-4": 0, "5+": 0}
    for excerpt in bundle.excerpts:
        meeting = meetings.get(excerpt.meeting_id)
        if meeting is None:
            continue
        bucket = "2" if meeting.participant_count <= 2 else "3-4"
        if meeting.participant_count >= 5:
            bucket = "5+"
        bucket_duration[bucket] += excerpt.end_ms - excerpt.start_ms
    for bucket, duration in bucket_duration.items():
        if duration < 60 * 60_000:
            issues.append(
                _issue(
                    "quota_speaker_count_bucket",
                    None,
                    f"Speaker-count bucket {bucket} is below 60 minutes.",
                )
            )

    high_overlap = sum(
        excerpt.end_ms - excerpt.start_ms
        for excerpt in bundle.excerpts
        if "overlap:high" in excerpt.slice_labels
    )
    if high_overlap < 30 * 60_000:
        issues.append(
            _issue(
                "quota_high_overlap_duration",
                None,
                "High-overlap duration must be at least 30 minutes.",
            )
        )
    code_switch = sum(
        excerpt.end_ms - excerpt.start_ms
        for excerpt in bundle.excerpts
        if "code_switch:yes" in excerpt.slice_labels
    )
    if code_switch < 90 * 60_000:
        issues.append(
            _issue(
                "quota_code_switch_duration",
                None,
                "Code-switch duration must be at least 90 minutes.",
            )
        )
    return issues


def _canonical_records(records: Iterable[BaseModel]) -> tuple[object, ...]:
    return tuple(record.model_dump(mode="json") for record in records)


def _dataset_closure(bundle: RealMeetingBundle) -> DatasetClosure:
    records = _canonical_records(
        (*bundle.meetings, *bundle.excerpts, *bundle.speakers, *bundle.segments)
    )
    paths = {
        *_MANIFEST_RELATIVE_PATHS,
        *(PurePosixPath(meeting.canonical_audio_path) for meeting in bundle.meetings),
        *(PurePosixPath(excerpt.annotation_path) for excerpt in bundle.excerpts),
    }
    return DatasetClosure(tuple(sorted(paths)), records)


def _test_closure(bundle: RealMeetingBundle) -> DatasetClosure:
    test_excerpts = tuple(excerpt for excerpt in bundle.excerpts if excerpt.split == "frozen_test")
    meeting_ids = {excerpt.meeting_id for excerpt in test_excerpts}
    excerpt_ids = {excerpt.excerpt_id for excerpt in test_excerpts}
    meetings = tuple(meeting for meeting in bundle.meetings if meeting.meeting_id in meeting_ids)
    speakers = tuple(speaker for speaker in bundle.speakers if speaker.meeting_id in meeting_ids)
    segments = tuple(segment for segment in bundle.segments if segment.excerpt_id in excerpt_ids)
    paths = tuple(
        sorted(
            {
                *(PurePosixPath(meeting.canonical_audio_path) for meeting in meetings),
                *(PurePosixPath(excerpt.annotation_path) for excerpt in test_excerpts),
            }
        )
    )
    records = _canonical_records((*test_excerpts, *meetings, *speakers, *segments))
    return DatasetClosure(paths, records)


def _hash_closure(
    descriptor: DatasetRecord,
    closure: DatasetClosure,
    file_bytes: dict[PurePosixPath, bytes],
    kind: str,
) -> str:
    inventory = [
        {"path": path.as_posix(), "sha256": sha256_bytes(file_bytes[path])}
        for path in sorted(closure.relative_paths, key=lambda item: item.as_posix())
        if path in file_bytes
    ]
    if len(inventory) != len(closure.relative_paths):
        return "sha256:" + "0" * 64
    descriptor_data = descriptor.model_dump(mode="json")
    descriptor_data.pop("dataset_hash")
    descriptor_data.pop("test_hash")
    inventory_hash = sha256_bytes(canonical_json_bytes(inventory))
    return sha256_bytes(
        canonical_json_bytes(
            {
                "kind": kind,
                "descriptor": descriptor_data,
                "records": closure.canonical_records,
                "file_inventory": inventory_hash,
            }
        )
    )
