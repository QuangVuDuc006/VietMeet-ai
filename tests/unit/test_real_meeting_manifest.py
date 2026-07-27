from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path, PurePosixPath

import pytest

from vietmeet.evaluation.real_meeting.elan import import_eaf
from vietmeet.evaluation.real_meeting.hashing import (
    DatasetClosure,
    build_dataset_hash,
    build_test_hash,
)
from vietmeet.evaluation.real_meeting.manifest import (
    RealMeetingBundle,
    load_bundle,
    validate_bundle,
)
from vietmeet.evaluation.real_meeting.privacy import ConsentRegistry, validate_private_root
from vietmeet.evaluation.real_meeting.reference import assemble_meeting_reference
from vietmeet.evaluation.real_meeting.schema import (
    DatasetRecord,
    ExcerptRecord,
    MeetingRecord,
    SegmentRecord,
    SpeakerRecord,
)

_VALIDATION_TIME = datetime(2026, 6, 1, tzinfo=UTC)


def _digest(data: bytes) -> str:
    return f"sha256:{sha256(data).hexdigest()}"


def _registry(location, references: set[str]) -> ConsentRegistry:
    records = [
        {
            "reference": reference,
            "form_version": "synthetic-v1",
            "allowed_purposes": ["benchmark"],
            "signed_at": "2026-01-01T00:00:00Z",
            "expires_at": "2027-01-01T00:00:00Z",
            "state": "active",
            "withdrawn_at": None,
        }
        for reference in sorted(references)
    ]
    (location.root / "consent.json").write_text(
        json.dumps({"schema_version": "consent_registry_v1", "records": records}),
        encoding="utf-8",
    )
    return ConsentRegistry.load(location, PurePosixPath("consent.json"))


def _valid_bundle(tmp_path: Path) -> tuple[RealMeetingBundle, ConsentRegistry]:
    repository = tmp_path / "repository"
    private = tmp_path / "private"
    repository.mkdir()
    private.mkdir()
    (private / "audio" / "canonical").mkdir(parents=True)
    (private / "annotations").mkdir()
    location = validate_private_root(private, repository)

    meetings: list[MeetingRecord] = []
    excerpts: list[ExcerptRecord] = []
    speakers: list[SpeakerRecord] = []
    segments: list[SegmentRecord] = []
    references: set[str] = set()
    captures = ("room_mic", "lapel_mic", "conference_device")
    accents = ("north", "central", "south")
    domains = ("engineering", "healthcare", "education")
    for index in range(18):
        meeting_id = f"synthetic_meeting_{index:03d}"
        excerpt_id = f"synthetic_excerpt_{index:03d}"
        participant_count = (2, 3, 5)[index // 6]
        participant_ids = tuple(
            f"synthetic_speaker_{index:03d}_{speaker_index:02d}"
            for speaker_index in range(participant_count)
        )
        audio = f"fictional-wave-{index}".encode()
        audio_path = f"audio/canonical/{meeting_id}.wav"
        (private / audio_path).write_bytes(audio)
        digest = _digest(audio)
        annotation = f"<ANNOTATION_DOCUMENT>synthetic-{index}</ANNOTATION_DOCUMENT>".encode()
        annotation_path = f"annotations/{excerpt_id}.eaf"
        (private / annotation_path).write_bytes(annotation)
        meetings.append(
            MeetingRecord(
                meeting_id=meeting_id,
                duration_ms=1_200_000,
                participant_count=participant_count,
                participant_speaker_ids=participant_ids,
                primary_capture=captures[index % len(captures)],
                audio_bytes=len(audio),
                canonical_audio_path=audio_path,
                canonical_audio_sha256=digest,
            )
        )
        split = "dev" if index < 6 else "frozen_test"
        labels = (
            f"domain:{domains[index % len(domains)]}",
            f"accent:{accents[index % len(accents)]}",
            "overlap:high" if index < 2 else "overlap:low",
            "code_switch:yes" if index < 5 else "code_switch:no",
        )
        excerpts.append(
            ExcerptRecord(
                excerpt_id=excerpt_id,
                meeting_id=meeting_id,
                start_ms=0,
                end_ms=1_200_000,
                split=split,
                frozen=split == "frozen_test",
                audio_sha256=digest,
                annotation_state="adjudicated",
                annotation_path=annotation_path,
                annotation_sha256=_digest(annotation),
                slice_labels=labels,
            )
        )
        for speaker_index, speaker_id in enumerate(participant_ids):
            reference = f"synthetic_consent_{index:03d}_{speaker_index:02d}"
            references.add(reference)
            speakers.append(
                SpeakerRecord(
                    speaker_id=speaker_id,
                    meeting_id=meeting_id,
                    subject_key=f"synthetic_subject_{index:03d}_{speaker_index:02d}",
                    consent_reference=reference,
                )
            )
        segments.append(
            SegmentRecord(
                segment_id=f"synthetic_segment_{index:03d}",
                excerpt_id=excerpt_id,
                meeting_id=meeting_id,
                speaker_id=participant_ids[0],
                start_ms=0,
                end_ms=1_200_000,
                verbatim_text="Xin chao nhom hu cau.",
                display_text="Xin chao nhom hu cau.",
                normalized_text="xin chao nhom hu cau",
                overlap_role="none",
                uncertainty="certain",
                scorable=True,
                review_state="adjudicated" if index < 5 else "draft",
            )
        )

    bundle = RealMeetingBundle(
        location=location,
        dataset=DatasetRecord(
            schema_version="real_meeting_v1",
            dataset_version="1.0.0",
            annotation_guideline_version="1.0.0",
            normalizer_version="task6-v1",
            privacy_classification="private",
            frozen=False,
        ),
        meetings=tuple(meetings),
        excerpts=tuple(excerpts),
        speakers=tuple(speakers),
        segments=tuple(segments),
        validation_time=_VALIDATION_TIME,
    )
    _write_bundle_manifests(bundle)
    return bundle, _registry(location, references)


def _codes(bundle: RealMeetingBundle, registry: ConsentRegistry, **kwargs: object) -> set[str]:
    return {issue.code for issue in validate_bundle(bundle, registry, **kwargs)}


def _write_bundle_manifests(bundle: RealMeetingBundle) -> None:
    root = bundle.location.root
    (root / "manifests").mkdir(exist_ok=True)
    (root / "dataset.json").write_text(
        json.dumps(bundle.dataset.model_dump(mode="json")), encoding="utf-8"
    )
    for name, records in (
        ("meetings", bundle.meetings),
        ("excerpts", bundle.excerpts),
        ("speakers", bundle.speakers),
        ("segments", bundle.segments),
    ):
        (root / "manifests" / f"{name}.jsonl").write_text(
            "".join(json.dumps(record.model_dump(mode="json")) + "\n" for record in records),
            encoding="utf-8",
        )


def _expected_hash_closures(bundle: RealMeetingBundle) -> tuple[DatasetClosure, DatasetClosure]:
    manifests = tuple(
        PurePosixPath(f"manifests/{name}.jsonl")
        for name in ("meetings", "excerpts", "speakers", "segments")
    )
    all_paths = {
        *manifests,
        *(PurePosixPath(meeting.canonical_audio_path) for meeting in bundle.meetings),
        *(PurePosixPath(excerpt.annotation_path) for excerpt in bundle.excerpts),
    }
    dataset_records = tuple(
        record.model_dump(mode="json")
        for record in (*bundle.meetings, *bundle.excerpts, *bundle.speakers, *bundle.segments)
    )
    test_excerpts = tuple(excerpt for excerpt in bundle.excerpts if excerpt.split == "frozen_test")
    test_meeting_ids = {excerpt.meeting_id for excerpt in test_excerpts}
    test_excerpt_ids = {excerpt.excerpt_id for excerpt in test_excerpts}
    test_meetings = tuple(
        meeting for meeting in bundle.meetings if meeting.meeting_id in test_meeting_ids
    )
    test_speakers = tuple(
        speaker for speaker in bundle.speakers if speaker.meeting_id in test_meeting_ids
    )
    test_segments = tuple(
        segment for segment in bundle.segments if segment.excerpt_id in test_excerpt_ids
    )
    test_paths = {
        *(PurePosixPath(meeting.canonical_audio_path) for meeting in test_meetings),
        *(PurePosixPath(excerpt.annotation_path) for excerpt in test_excerpts),
    }
    test_records = tuple(
        record.model_dump(mode="json")
        for record in (*test_excerpts, *test_meetings, *test_speakers, *test_segments)
    )
    return (
        DatasetClosure(tuple(sorted(all_paths)), dataset_records),
        DatasetClosure(tuple(sorted(test_paths)), test_records),
    )


def _with_valid_hashes(bundle: RealMeetingBundle) -> RealMeetingBundle:
    descriptor = bundle.dataset.model_copy(
        update={
            "frozen": True,
            "frozen_at": datetime(2026, 4, 1, tzinfo=UTC),
            "dataset_hash": "sha256:" + "0" * 64,
            "test_hash": "sha256:" + "0" * 64,
        }
    )
    unhashed = replace(bundle, dataset=descriptor)
    dataset_closure, test_closure = _expected_hash_closures(unhashed)
    descriptor = descriptor.model_copy(
        update={
            "dataset_hash": build_dataset_hash(descriptor, dataset_closure, bundle.location.root),
            "test_hash": build_test_hash(descriptor, test_closure, bundle.location.root),
        }
    )
    return replace(bundle, dataset=descriptor)


def test_valid_bundle_passes_all_hard_gates(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)

    assert validate_bundle(bundle, registry) == ()


def test_load_bundle_strictly_decodes_fixed_json_and_jsonl_files(tmp_path: Path) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    _write_bundle_manifests(bundle)

    loaded = load_bundle(bundle.location)

    assert loaded.dataset == bundle.dataset
    assert loaded.meetings == bundle.meetings
    assert loaded.excerpts == bundle.excerpts
    assert loaded.speakers == bundle.speakers
    assert loaded.segments == bundle.segments


@pytest.mark.parametrize(
    ("relative_path", "payload", "expected"),
    [
        ("manifests/meetings.jsonl", "{}\n\n", "blank JSONL"),
        ("manifests/meetings.jsonl", '{"meeting_id":"a","meeting_id":"b"}\n', "duplicate JSON key"),
        ("dataset.json", "[]", "JSON object"),
    ],
)
def test_load_bundle_rejects_non_strict_json(
    tmp_path: Path, relative_path: str, payload: str, expected: str
) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    root = bundle.location.root
    _write_bundle_manifests(bundle)
    (root / relative_path).write_text(payload, encoding="utf-8")

    with pytest.raises(ValueError, match=expected):
        load_bundle(bundle.location)


@pytest.mark.parametrize(
    "relative_path",
    [
        "manifests/meetings.jsonl",
        "manifests/excerpts.jsonl",
        "manifests/speakers.jsonl",
        "manifests/segments.jsonl",
    ],
)
def test_every_jsonl_manifest_rejects_duplicate_keys(tmp_path: Path, relative_path: str) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    root = bundle.location.root
    _write_bundle_manifests(bundle)
    (root / relative_path).write_text('{"id":"first","id":"second"}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate JSON key"):
        load_bundle(bundle.location)


def test_loader_sanitizes_schema_errors(tmp_path: Path) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    root = bundle.location.root
    _write_bundle_manifests(bundle)
    canary = "PRIVATE_PERSON_AND_PATH_CANARY"
    (root / "manifests" / "meetings.jsonl").write_text(
        json.dumps({"meeting_id": canary, "unknown_private_field": canary}) + "\n",
        encoding="utf-8",
    )
    for name in ("excerpts", "speakers", "segments"):
        (root / "manifests" / f"{name}.jsonl").write_text("{}\n", encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        load_bundle(bundle.location)

    assert canary not in str(caught.value)
    assert str(bundle.location.root) not in str(caught.value)
    assert caught.value.__cause__ is None


def test_missing_manifest_file_fails_without_disclosing_private_path(tmp_path: Path) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    (bundle.location.root / "dataset.json").unlink()

    with pytest.raises(FileNotFoundError) as caught:
        load_bundle(bundle.location)

    message = str(caught.value)
    assert str(bundle.location.root) not in message
    assert "dataset.json" not in message


@pytest.mark.parametrize(
    ("collection", "expected_code"),
    [
        ("meetings", "duplicate_meeting_id"),
        ("excerpts", "duplicate_excerpt_id"),
        ("speakers", "duplicate_speaker_id"),
        ("segments", "duplicate_segment_id"),
    ],
)
def test_duplicate_ids_are_reported(tmp_path: Path, collection: str, expected_code: str) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    records = getattr(bundle, collection)
    changed = replace(bundle, **{collection: (*records, records[0])})

    assert expected_code in _codes(changed, registry, verify_files=False)


@pytest.mark.parametrize(
    ("change", "expected_code"),
    [
        ({"excerpt": {"meeting_id": "missing_meeting"}}, "excerpt_meeting_missing"),
        ({"speaker": {"meeting_id": "missing_meeting"}}, "speaker_meeting_missing"),
        ({"segment": {"excerpt_id": "missing_excerpt"}}, "segment_excerpt_missing"),
        ({"segment": {"speaker_id": "missing_speaker"}}, "segment_speaker_missing"),
    ],
)
def test_foreign_keys_are_reported(
    tmp_path: Path, change: dict[str, dict[str, str]], expected_code: str
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    if "excerpt" in change:
        records = (bundle.excerpts[0].model_copy(update=change["excerpt"]), *bundle.excerpts[1:])
        bundle = replace(bundle, excerpts=records)
    elif "speaker" in change:
        records = (bundle.speakers[0].model_copy(update=change["speaker"]), *bundle.speakers[1:])
        bundle = replace(bundle, speakers=records)
    else:
        records = (bundle.segments[0].model_copy(update=change["segment"]), *bundle.segments[1:])
        bundle = replace(bundle, segments=records)

    assert expected_code in _codes(bundle, registry, verify_files=False)


def test_participant_count_and_membership_are_cross_checked(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    meeting = bundle.meetings[0].model_copy(
        update={"participant_count": 3, "participant_speaker_ids": None}
    )
    bundle = replace(bundle, meetings=(meeting, *bundle.meetings[1:]))

    codes = _codes(bundle, registry, verify_files=False)

    assert "participant_count_mismatch" in codes


def test_meeting_and_subject_leakage_are_reported(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    leaked_excerpt = bundle.excerpts[6].model_copy(
        update={
            "excerpt_id": "synthetic_leaked_excerpt",
            "meeting_id": bundle.excerpts[0].meeting_id,
        }
    )
    leaked_speaker = bundle.speakers[-1].model_copy(
        update={"subject_key": bundle.speakers[0].subject_key}
    )
    bundle = replace(
        bundle,
        excerpts=(*bundle.excerpts, leaked_excerpt),
        speakers=(*bundle.speakers[:-1], leaked_speaker),
    )

    codes = _codes(bundle, registry, verify_files=False)

    assert "meeting_split_leakage" in codes
    assert "subject_split_leakage" in codes


def test_segment_relationship_bounds_and_normalization_are_checked(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    segment = bundle.segments[0].model_copy(
        update={
            "meeting_id": bundle.meetings[1].meeting_id,
            "start_ms": 1_199_999,
            "end_ms": 1_200_001,
            "normalized_text": "PRIVATE WRONG TRANSCRIPT",
        }
    )
    bundle = replace(bundle, segments=(segment, *bundle.segments[1:]))

    codes = _codes(bundle, registry, verify_files=False)

    assert "segment_meeting_mismatch" in codes
    assert "segment_outside_excerpt" in codes
    assert "normalization_mismatch" in codes


def test_only_the_frozen_task6_normalizer_contract_is_accepted(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    descriptor = bundle.dataset.model_copy(update={"normalizer_version": "future-private-v2"})

    assert "unsupported_normalizer_version" in _codes(
        replace(bundle, dataset=descriptor), registry, verify_files=False
    )


def test_same_speaker_segments_must_not_overlap(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    first = bundle.segments[0].model_copy(update={"end_ms": 700_000})
    second = first.model_copy(
        update={"segment_id": "synthetic_segment_overlap", "start_ms": 600_000}
    )
    bundle = replace(bundle, segments=(first, second, *bundle.segments[1:]))

    assert "same_speaker_overlap" in _codes(bundle, registry, verify_files=False)


def test_excerpts_from_the_same_meeting_must_not_overlap(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    overlapping = bundle.excerpts[0].model_copy(
        update={"excerpt_id": "synthetic_overlapping_excerpt"}
    )

    codes = _codes(
        replace(bundle, excerpts=(*bundle.excerpts, overlapping)),
        registry,
        verify_files=False,
    )

    assert "same_meeting_excerpt_overlap" in codes


def test_canonical_audio_path_and_checksum_cannot_be_reused_across_meetings(
    tmp_path: Path,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    reused = bundle.meetings[1].model_copy(
        update={
            "canonical_audio_path": bundle.meetings[0].canonical_audio_path,
            "canonical_audio_sha256": bundle.meetings[0].canonical_audio_sha256,
            "audio_bytes": bundle.meetings[0].audio_bytes,
        }
    )

    codes = _codes(
        replace(bundle, meetings=(bundle.meetings[0], reused, *bundle.meetings[2:])),
        registry,
        verify_files=False,
    )

    assert "canonical_audio_path_reused" in codes
    assert "canonical_audio_checksum_reused" in codes


@pytest.mark.parametrize(
    ("ranks", "group_ids", "expected_code"),
    [
        ((1, 2, 3), ("group", "group", "group"), "overlap_group_rank_zero"),
        ((0, 2, 3), ("group", "group", "group"), "overlap_group_ranks"),
        ((1, 0, 2), ("group", "group", "group"), "overlap_group_order"),
        ((0, 1, 0), ("group-a", "group-a", "group-b"), "overlap_group_inconsistent"),
    ],
)
def test_overlap_groups_have_one_primary_and_deterministic_contiguous_ranks(
    tmp_path: Path,
    ranks: tuple[int, int, int],
    group_ids: tuple[str, str, str],
    expected_code: str,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    excerpt = bundle.excerpts[6]
    speaker_ids = bundle.meetings[6].participant_speaker_ids
    assert speaker_ids is not None
    intervals = ((0, 10_000), (0, 8_000), (1_000, 7_000))
    records = tuple(
        SegmentRecord(
            segment_id=f"synthetic_group_segment_{index}",
            excerpt_id=excerpt.excerpt_id,
            meeting_id=excerpt.meeting_id,
            speaker_id=speaker_ids[index],
            start_ms=start,
            end_ms=end,
            verbatim_text="noi dung hu cau",
            display_text="noi dung hu cau",
            normalized_text="noi dung hu cau",
            overlap_role="primary" if rank == 0 else "secondary",
            overlap_group_id=group_ids[index],
            overlap_rank=rank,
            uncertainty="certain",
            scorable=True,
            review_state="adjudicated",
        )
        for index, ((start, end), rank) in enumerate(zip(intervals, ranks, strict=True))
    )
    changed = replace(
        bundle,
        segments=(*bundle.segments[:6], *records, *bundle.segments[7:]),
    )

    assert expected_code in _codes(changed, registry, verify_files=False)


def test_imported_unscorable_and_event_overlaps_do_not_require_speech_groups(
    tmp_path: Path,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    excerpt_index = 12
    excerpt = bundle.excerpts[excerpt_index]
    speaker_ids = bundle.meetings[excerpt_index].participant_speaker_ids
    assert speaker_ids is not None
    eaf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ANNOTATION_DOCUMENT><HEADER MEDIA_FILE="" TIME_UNITS="milliseconds" />'
        '<TIME_ORDER><TIME_SLOT TIME_SLOT_ID="t1" TIME_VALUE="0" />'
        '<TIME_SLOT TIME_SLOT_ID="t2" TIME_VALUE="500" />'
        '<TIME_SLOT TIME_SLOT_ID="t3" TIME_VALUE="100" />'
        '<TIME_SLOT TIME_SLOT_ID="t4" TIME_VALUE="300" />'
        '<TIME_SLOT TIME_SLOT_ID="t5" TIME_VALUE="150" />'
        '<TIME_SLOT TIME_SLOT_ID="t6" TIME_VALUE="250" /></TIME_ORDER>'
        f'<TIER TIER_ID="{speaker_ids[0]}"><ANNOTATION><ALIGNABLE_ANNOTATION '
        'ANNOTATION_ID="a1" TIME_SLOT_REF1="t1" TIME_SLOT_REF2="t2">'
        "<ANNOTATION_VALUE>[UNK]</ANNOTATION_VALUE></ALIGNABLE_ANNOTATION></ANNOTATION></TIER>"
        f'<TIER TIER_ID="{speaker_ids[1]}"><ANNOTATION><ALIGNABLE_ANNOTATION '
        'ANNOTATION_ID="a2" TIME_SLOT_REF1="t1" TIME_SLOT_REF2="t2">'
        "<ANNOTATION_VALUE>[noise]</ANNOTATION_VALUE></ALIGNABLE_ANNOTATION></ANNOTATION></TIER>"
        f'<TIER TIER_ID="{speaker_ids[2]}"><ANNOTATION><ALIGNABLE_ANNOTATION '
        'ANNOTATION_ID="a3" TIME_SLOT_REF1="t3" TIME_SLOT_REF2="t4">'
        "<ANNOTATION_VALUE>keep primary</ANNOTATION_VALUE>"
        "</ALIGNABLE_ANNOTATION></ANNOTATION></TIER>"
        f'<TIER TIER_ID="{speaker_ids[3]}"><ANNOTATION><ALIGNABLE_ANNOTATION '
        'ANNOTATION_ID="a4" TIME_SLOT_REF1="t5" TIME_SLOT_REF2="t6">'
        "<ANNOTATION_VALUE>drop secondary</ANNOTATION_VALUE>"
        "</ALIGNABLE_ANNOTATION></ANNOTATION></TIER></ANNOTATION_DOCUMENT>"
    ).encode()
    annotation_path = PurePosixPath(excerpt.annotation_path)
    (bundle.location.root / annotation_path).write_bytes(eaf)
    excerpt = excerpt.model_copy(update={"annotation_sha256": _digest(eaf)})
    meeting_speakers = tuple(
        speaker for speaker in bundle.speakers if speaker.meeting_id == excerpt.meeting_id
    )

    imported = import_eaf(bundle.location, annotation_path, excerpt, meeting_speakers)
    changed = replace(
        bundle,
        excerpts=(*bundle.excerpts[:excerpt_index], excerpt, *bundle.excerpts[excerpt_index + 1 :]),
        segments=(
            *bundle.segments[:excerpt_index],
            *imported,
            *bundle.segments[excerpt_index + 1 :],
        ),
    )
    codes = _codes(changed, registry, verify_files=False)
    reference = assemble_meeting_reference(imported)

    assert "overlap_group_missing" not in codes
    assert "overlap_group_inconsistent" not in codes
    assert reference.verbatim_text == "keep primary"
    primary = next(segment for segment in imported if segment.verbatim_text == "keep primary")
    assert primary.overlap_role == "primary"


@pytest.mark.parametrize(("role", "rank"), [("primary", 1), ("secondary", 0)])
def test_overlap_rank_zero_is_reserved_for_primary_role(
    tmp_path: Path, role: str, rank: int
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    segment = bundle.segments[6].model_copy(
        update={
            "overlap_role": role,
            "overlap_group_id": "synthetic_rank_group",
            "overlap_rank": rank,
        }
    )
    changed = replace(bundle, segments=(*bundle.segments[:6], segment, *bundle.segments[7:]))

    assert "overlap_rank_role_mismatch" in _codes(changed, registry, verify_files=False)


def test_overlap_group_cannot_span_meetings_or_excerpts(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    first = bundle.segments[0].model_copy(
        update={
            "overlap_role": "primary",
            "overlap_group_id": "synthetic_cross_scope_group",
            "overlap_rank": 0,
        }
    )
    second = bundle.segments[1].model_copy(
        update={
            "segment_id": "synthetic_cross_scope_segment",
            "overlap_role": "secondary",
            "overlap_group_id": "synthetic_cross_scope_group",
            "overlap_rank": 1,
        }
    )
    changed = replace(bundle, segments=(first, second, *bundle.segments[2:]))

    assert "overlap_group_scope_mismatch" in _codes(changed, registry, verify_files=False)


def test_overlapping_speakers_cannot_omit_overlap_group_metadata(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    excerpt = bundle.excerpts[6]
    speaker_ids = bundle.meetings[6].participant_speaker_ids
    assert speaker_ids is not None
    records = tuple(
        SegmentRecord(
            segment_id=f"synthetic_missing_group_{index}",
            excerpt_id=excerpt.excerpt_id,
            meeting_id=excerpt.meeting_id,
            speaker_id=speaker_ids[index],
            start_ms=0,
            end_ms=10_000,
            verbatim_text="noi dung hu cau",
            display_text="noi dung hu cau",
            normalized_text="noi dung hu cau",
            overlap_role="none",
            uncertainty="certain",
            scorable=True,
            review_state="adjudicated",
        )
        for index in range(2)
    )
    changed = replace(bundle, segments=(*bundle.segments[:6], *records, *bundle.segments[7:]))

    assert "overlap_group_missing" in _codes(changed, registry, verify_files=False)


def test_exact_byte_size_and_checksum_are_verified(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    audio_path = bundle.location.root / bundle.meetings[0].canonical_audio_path
    audio_path.write_bytes(b"tampered synthetic bytes")

    codes = _codes(bundle, registry)

    assert "audio_size_mismatch" in codes
    assert "audio_checksum_mismatch" in codes


def test_absolute_unc_traversal_and_missing_manifest_paths_fail_safely(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    unsafe_paths = (
        "../secret.wav",
        "/secret.wav",
        "//server/share/secret.wav",
        "C:/secret.wav",
        "audio/canonical/secret.wav:stream",
        "audio/canonical/secret.wav. ",
        "CON/secret.wav",
    )
    observed: set[str] = set()
    for unsafe_path in unsafe_paths:
        meeting = bundle.meetings[0].model_copy(update={"canonical_audio_path": unsafe_path})
        changed = replace(bundle, meetings=(meeting, *bundle.meetings[1:]))
        issues = validate_bundle(changed, registry)
        observed.update(issue.code for issue in issues)
        for issue in issues:
            assert str(bundle.location.root) not in issue.message
            assert unsafe_path not in issue.message
    missing = bundle.meetings[0].model_copy(
        update={"canonical_audio_path": "audio/canonical/missing.wav"}
    )
    observed.update(_codes(replace(bundle, meetings=(missing, *bundle.meetings[1:])), registry))

    assert "unsafe_audio_path" in observed
    assert "audio_file_missing" in observed


def test_security_boundary_violation_aborts_before_any_audio_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    unsafe = bundle.meetings[0].model_copy(update={"canonical_audio_path": "../escape.wav"})
    bundle = replace(bundle, meetings=(unsafe, *bundle.meetings[1:]))

    def forbidden_read(*args: object, **kwargs: object) -> bytes:
        raise AssertionError("audio opened after a security-boundary violation")

    monkeypatch.setattr(Path, "read_bytes", forbidden_read)

    issues = validate_bundle(bundle, registry)

    assert "unsafe_audio_path" in {issue.code for issue in issues}


def test_hash_mismatches_are_reported_for_frozen_descriptor(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    descriptor = bundle.dataset.model_copy(
        update={
            "frozen": True,
            "frozen_at": datetime(2026, 4, 1, tzinfo=UTC),
            "dataset_hash": "sha256:" + "a" * 64,
            "test_hash": "sha256:" + "b" * 64,
        }
    )

    codes = _codes(replace(bundle, dataset=descriptor), registry)

    assert "dataset_hash_mismatch" in codes
    assert "test_hash_mismatch" in codes


def test_valid_dataset_and_test_closure_hashes_are_accepted(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    bundle = _with_valid_hashes(bundle)

    codes = _codes(bundle, registry)

    assert "dataset_hash_mismatch" not in codes
    assert "test_hash_mismatch" not in codes


def test_test_hash_ignores_dev_only_record_and_manifest_mutations(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    bundle = _with_valid_hashes(bundle)
    changed_meeting = bundle.meetings[0].model_copy(update={"primary_capture": "phone"})
    changed = replace(bundle, meetings=(changed_meeting, *bundle.meetings[1:]))
    _write_bundle_manifests(changed)

    codes = _codes(changed, registry)

    assert "dataset_hash_mismatch" in codes
    assert "test_hash_mismatch" not in codes


def test_test_hash_changes_for_frozen_test_transitive_record_mutation(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    bundle = _with_valid_hashes(bundle)
    changed_meeting = bundle.meetings[6].model_copy(update={"primary_capture": "phone"})
    changed = replace(
        bundle, meetings=(*bundle.meetings[:6], changed_meeting, *bundle.meetings[7:])
    )
    _write_bundle_manifests(changed)

    codes = _codes(changed, registry)

    assert "test_hash_mismatch" in codes


@pytest.mark.parametrize("kind", ["manifest", "annotation"])
def test_one_byte_private_closure_mutation_invalidates_hashes(tmp_path: Path, kind: str) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    bundle = _with_valid_hashes(bundle)
    if kind == "manifest":
        target = bundle.location.root / "manifests" / "segments.jsonl"
    else:
        target = bundle.location.root / bundle.excerpts[6].annotation_path
    target.write_bytes(target.read_bytes() + b"x")

    codes = _codes(bundle, registry)

    assert "dataset_hash_mismatch" in codes
    if kind == "annotation":
        assert "test_hash_mismatch" in codes
        assert "annotation_checksum_mismatch" in codes
    else:
        assert "test_hash_mismatch" not in codes


def test_file_verification_and_hashing_use_capability_owned_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    bundle = _with_valid_hashes(bundle)

    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("unconfined Path.read_* helper was called")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    codes = _codes(bundle, registry)

    assert "dataset_hash_mismatch" not in codes
    assert "test_hash_mismatch" not in codes


def test_annotation_path_and_checksum_cannot_be_reused_by_another_excerpt(
    tmp_path: Path,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    source = bundle.excerpts[0]
    reused = bundle.excerpts[6].model_copy(
        update={
            "annotation_path": source.annotation_path,
            "annotation_sha256": source.annotation_sha256,
        }
    )
    changed = replace(bundle, excerpts=(*bundle.excerpts[:6], reused, *bundle.excerpts[7:]))

    codes = _codes(changed, registry, verify_files=False)

    assert "annotation_path_reused" in codes
    assert "annotation_checksum_reused" in codes


def test_consent_fails_closed_before_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    registry = _registry(bundle.location, set())

    def forbidden_hash(*args: object, **kwargs: object) -> str:
        raise AssertionError("hashing happened before consent passed")

    monkeypatch.setattr("vietmeet.evaluation.real_meeting.manifest._hash_closure", forbidden_hash)

    issues = validate_bundle(bundle, registry)

    assert "consent_missing" in {issue.code for issue in issues}


def test_consent_fails_closed_before_checksum_file_access(tmp_path: Path) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    registry = _registry(bundle.location, set())
    for meeting in bundle.meetings:
        (bundle.location.root / meeting.canonical_audio_path).unlink()

    issues = validate_bundle(bundle, registry)
    codes = {issue.code for issue in issues}

    assert "consent_missing" in codes
    assert "audio_file_missing" not in codes


@pytest.mark.parametrize(
    ("registry_change", "expected_code"),
    [
        ({"allowed_purposes": ["annotation"]}, "consent_scope_mismatch"),
        ({"expires_at": "2026-05-01T00:00:00Z"}, "consent_expired"),
        (
            {"state": "withdrawn", "withdrawn_at": "2026-05-01T00:00:00Z"},
            "consent_withdrawn",
        ),
    ],
)
def test_bundle_reports_non_active_consent(
    tmp_path: Path, registry_change: dict[str, object], expected_code: str
) -> None:
    bundle, _ = _valid_bundle(tmp_path)
    first_reference = bundle.speakers[0].consent_reference
    references = {speaker.consent_reference for speaker in bundle.speakers}
    records = []
    for reference in sorted(references):
        record: dict[str, object] = {
            "reference": reference,
            "form_version": "synthetic-v1",
            "allowed_purposes": ["benchmark"],
            "signed_at": "2026-01-01T00:00:00Z",
            "expires_at": "2027-01-01T00:00:00Z",
            "state": "active",
            "withdrawn_at": None,
        }
        if reference == first_reference:
            record.update(registry_change)
        records.append(record)
    path = bundle.location.root / "consent_changed.json"
    path.write_text(
        json.dumps({"schema_version": "consent_registry_v1", "records": records}),
        encoding="utf-8",
    )
    registry = ConsentRegistry.load(bundle.location, PurePosixPath("consent_changed.json"))

    assert expected_code in _codes(bundle, registry, verify_files=False)


@pytest.mark.parametrize(
    ("mutation", "expected_code"),
    [
        ("total", "quota_total_duration"),
        ("dev", "quota_dev_duration"),
        ("test", "quota_frozen_test_duration"),
        ("subjects", "quota_unique_subjects"),
        ("double", "quota_double_annotated_duration"),
        ("unscorable", "quota_unscorable_frozen_test"),
        ("speaker_bucket", "quota_speaker_count_bucket"),
        ("overlap", "quota_high_overlap_duration"),
        ("code_switch", "quota_code_switch_duration"),
    ],
)
def test_hard_quota_failures_are_reported(
    tmp_path: Path, mutation: str, expected_code: str
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    if mutation == "total":
        bundle = replace(bundle, excerpts=bundle.excerpts[:-1], segments=bundle.segments[:-1])
    elif mutation == "dev":
        changed = bundle.excerpts[0].model_copy(update={"split": "frozen_test", "frozen": True})
        bundle = replace(bundle, excerpts=(changed, *bundle.excerpts[1:]))
    elif mutation == "test":
        changed = bundle.excerpts[6].model_copy(update={"split": "dev", "frozen": False})
        bundle = replace(bundle, excerpts=(*bundle.excerpts[:6], changed, *bundle.excerpts[7:]))
    elif mutation == "subjects":
        bundle = replace(
            bundle,
            speakers=tuple(
                speaker.model_copy(update={"subject_key": "synthetic_shared_subject"})
                for speaker in bundle.speakers
            ),
        )
    elif mutation == "double":
        bundle = replace(
            bundle,
            excerpts=tuple(
                excerpt.model_copy(update={"annotation_state": "draft"})
                for excerpt in bundle.excerpts
            ),
        )
    elif mutation == "unscorable":
        changed = bundle.segments[6].model_copy(
            update={"uncertainty": "unscorable", "scorable": False, "end_ms": 800_000}
        )
        bundle = replace(bundle, segments=(*bundle.segments[:6], changed, *bundle.segments[7:]))
    elif mutation == "speaker_bucket":
        meetings = tuple(
            meeting.model_copy(update={"participant_count": 2, "participant_speaker_ids": None})
            for meeting in bundle.meetings
        )
        bundle = replace(bundle, meetings=meetings)
    elif mutation == "overlap":
        excerpts = tuple(
            excerpt.model_copy(
                update={
                    "slice_labels": tuple(
                        label for label in excerpt.slice_labels if label != "overlap:high"
                    )
                }
            )
            for excerpt in bundle.excerpts
        )
        bundle = replace(bundle, excerpts=excerpts)
    else:
        excerpts = tuple(
            excerpt.model_copy(
                update={
                    "slice_labels": tuple(
                        label for label in excerpt.slice_labels if label != "code_switch:yes"
                    )
                }
            )
            for excerpt in bundle.excerpts
        )
        bundle = replace(bundle, excerpts=excerpts)

    assert expected_code in _codes(bundle, registry, verify_files=False)


def test_no_unversioned_soft_target_threshold_is_invented(
    tmp_path: Path,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    meetings = tuple(
        meeting.model_copy(update={"primary_capture": "room_mic"}) for meeting in bundle.meetings
    )
    excerpts = tuple(
        excerpt.model_copy(
            update={
                "slice_labels": tuple(
                    label
                    for label in excerpt.slice_labels
                    if not label.startswith(("domain:", "accent:"))
                )
            }
        )
        for excerpt in bundle.excerpts
    )

    issues = validate_bundle(
        replace(bundle, meetings=meetings, excerpts=excerpts), registry, verify_files=False
    )

    assert not any(issue.code.startswith("target_deviation_") for issue in issues)


def test_validation_issues_never_include_private_paths_text_or_subject_keys(
    tmp_path: Path,
) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    sensitive_text = "PRIVATE PERSON SAID THIS"
    sensitive_subject = "PRIVATE_SUBJECT_KEY"
    segment = bundle.segments[0].model_copy(
        update={"verbatim_text": sensitive_text, "normalized_text": "wrong"}
    )
    speaker = bundle.speakers[0].model_copy(update={"subject_key": sensitive_subject})
    bundle = replace(
        bundle,
        segments=(segment, *bundle.segments[1:]),
        speakers=(speaker, *bundle.speakers[1:]),
    )

    issues = validate_bundle(bundle, registry, verify_files=False)
    messages = " ".join(issue.message for issue in issues)

    assert str(bundle.location.root) not in messages
    assert sensitive_text not in messages
    assert sensitive_subject not in messages
    assert all(issue.record_id is None or "PRIVATE" not in issue.record_id for issue in issues)


def test_unsafe_record_ids_are_not_copied_into_issues(tmp_path: Path) -> None:
    bundle, registry = _valid_bundle(tmp_path)
    canary = "PRIVATE PERSON/absolute/path"
    meeting = bundle.meetings[0].model_copy(update={"meeting_id": canary})
    bundle = replace(bundle, meetings=(meeting, meeting, *bundle.meetings[1:]))

    issues = validate_bundle(bundle, registry, verify_files=False)

    assert issues
    assert all(issue.record_id != canary for issue in issues)
    assert canary not in " ".join(issue.message for issue in issues)


def test_gitignore_blocks_private_bundle_artifacts_but_preserves_examples() -> None:
    repository = Path(__file__).parents[2]
    private_paths = (
        "benchmarks/datasets/real_meeting_v1/private/audio.wav",
        "benchmarks/datasets/real_meeting_v1/dataset.json",
        "benchmarks/datasets/real_meeting_v1/manifests/meetings.jsonl",
        "benchmarks/datasets/real_meeting_v1/annotations/meeting.eaf",
        "benchmarks/datasets/real_meeting_v1/checksums/sha256.txt",
        "benchmarks/datasets/real_meeting_v1/predictions/run.jsonl",
        "benchmarks/datasets/real_meeting_v1/checkpoints/meeting.json",
        "benchmarks/datasets/real_meeting_v1/resource_traces/resources.jsonl",
        "benchmarks/datasets/real_meeting_v1/reports/private/report.md",
        "benchmarks/datasets/real_meeting_v1/audio/original/source.wav",
        "benchmarks/datasets/real_meeting_v1/audio/canonical/meeting.wav",
        "benchmarks/datasets/real_meeting_v1/consent/registry.json",
        "benchmarks/datasets/real_meeting_v1/subject_mappings/subjects.json",
    )
    for relative_path in private_paths:
        result = subprocess.run(
            ["git", "check-ignore", "--quiet", relative_path],
            cwd=repository,
            check=False,
        )
        assert result.returncode == 0, relative_path

    example = subprocess.run(
        [
            "git",
            "check-ignore",
            "--quiet",
            "benchmarks/datasets/real_meeting_v1/manifests/meetings.example.jsonl",
        ],
        cwd=repository,
        check=False,
    )
    assert example.returncode == 1
