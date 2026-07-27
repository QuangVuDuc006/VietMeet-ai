from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath

import pytest
from scripts.import_elan_annotations import build_parser, main

from vietmeet.evaluation.real_meeting.elan import import_eaf
from vietmeet.evaluation.real_meeting.privacy import ValidatedPrivateLocation, validate_private_root
from vietmeet.evaluation.real_meeting.schema import ExcerptRecord, SpeakerRecord


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _eaf(
    annotations: tuple[tuple[str, str, str, str], ...] = (
        ("speaker_a", "ts1", "ts2", "Xin chào, Việt Nam!"),
    ),
    *,
    time_slots: tuple[tuple[str, int], ...] = (("ts1", 100), ("ts2", 700)),
    media_attribute: str = 'RELATIVE_MEDIA_URL="audio/canonical/not-present.wav"',
) -> bytes:
    slots = "".join(
        f'<TIME_SLOT TIME_SLOT_ID="{slot_id}" TIME_VALUE="{value}" />'
        for slot_id, value in time_slots
    )
    tiers: dict[str, list[tuple[str, str, str]]] = {}
    for tier_id, start_ref, end_ref, text in annotations:
        tiers.setdefault(tier_id, []).append((start_ref, end_ref, text))
    tier_xml = "".join(
        f'<TIER TIER_ID="{tier_id}">'
        + "".join(
            "<ANNOTATION><ALIGNABLE_ANNOTATION "
            f'ANNOTATION_ID="a{tier_index}_{index}" TIME_SLOT_REF1="{start_ref}" '
            f'TIME_SLOT_REF2="{end_ref}"><ANNOTATION_VALUE>{text}</ANNOTATION_VALUE>'
            "</ALIGNABLE_ANNOTATION></ANNOTATION>"
            for index, (start_ref, end_ref, text) in enumerate(records, start=1)
        )
        + "</TIER>"
        for tier_index, (tier_id, records) in enumerate(tiers.items(), start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ANNOTATION_DOCUMENT><HEADER MEDIA_FILE="" TIME_UNITS="milliseconds">'
        f'<MEDIA_DESCRIPTOR {media_attribute} MIME_TYPE="audio/wav" />'
        f"</HEADER><TIME_ORDER>{slots}</TIME_ORDER>{tier_xml}</ANNOTATION_DOCUMENT>"
    ).encode()


def _fixture(
    tmp_path: Path,
    eaf_bytes: bytes | None = None,
    *,
    excerpt_start_ms: int = 0,
) -> tuple[object, PurePosixPath, ExcerptRecord, tuple[SpeakerRecord, ...]]:
    repository = Path(__file__).parents[2]
    private = tmp_path / "private"
    (private / "annotations").mkdir(parents=True)
    relative = PurePosixPath("annotations/synthetic.eaf")
    data = _eaf() if eaf_bytes is None else eaf_bytes
    (private / relative).write_bytes(data)
    location = validate_private_root(private, repository)
    excerpt = ExcerptRecord(
        excerpt_id="excerpt_001",
        meeting_id="meeting_001",
        start_ms=excerpt_start_ms,
        end_ms=excerpt_start_ms + 1_200_000,
        split="dev",
        frozen=False,
        audio_sha256="sha256:" + "0" * 64,
        annotation_state="adjudicated",
        annotation_path=relative.as_posix(),
        annotation_sha256=_digest(data),
    )
    speakers = (
        SpeakerRecord(
            speaker_id="speaker_a",
            meeting_id="meeting_001",
            subject_key="subject_a",
            consent_reference="consent_a",
        ),
        SpeakerRecord(
            speaker_id="speaker_b",
            meeting_id="meeting_001",
            subject_key="subject_b",
            consent_reference="consent_b",
        ),
    )
    return location, relative, excerpt, speakers


def test_imports_unicode_speaker_tiers_with_deterministic_derived_fields(
    tmp_path: Path,
) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)

    first = import_eaf(location, relative, excerpt, speakers)
    second = import_eaf(location, relative, excerpt, speakers)

    assert first == second
    assert len(first) == 1
    assert first[0].segment_id == "excerpt_001_segment_000001"
    assert first[0].start_ms == 100
    assert first[0].end_ms == 700
    assert first[0].speaker_id == "speaker_a"
    assert first[0].verbatim_text == "Xin chào, Việt Nam!"
    assert first[0].display_text == "Xin chào, Việt Nam!"
    assert first[0].normalized_text == "xin chào việt nam"
    assert first[0].review_state == "adjudicated"
    assert first[0].overlap_role == "none"


def test_import_reads_eaf_only_through_private_capability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)

    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("unconfined Path read helper was called")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    assert import_eaf(location, relative, excerpt, speakers)


@pytest.mark.parametrize(
    "declaration",
    (
        b'<!DOCTYPE ANNOTATION_DOCUMENT SYSTEM "private.dtd">',
        b"<!doctype ANNOTATION_DOCUMENT [<!ELEMENT x ANY>]>",
        b'<!EnTiTy private "sensitive">',
    ),
)
def test_rejects_dtd_and_entity_declarations_before_xml_parse(
    tmp_path: Path, declaration: bytes
) -> None:
    data = declaration + _eaf()
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    with pytest.raises(ValueError, match="unsafe XML declaration") as error:
        import_eaf(location, relative, excerpt, speakers)

    assert "private.dtd" not in str(error.value)


@pytest.mark.parametrize(
    "data",
    (
        _eaf().decode().encode("utf-16"),
        b"\xef\xbb\xbf" + _eaf(),
        b"\xff\xfe" + _eaf(),
    ),
)
def test_requires_bom_free_strict_utf8(tmp_path: Path, data: bytes) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    with pytest.raises(ValueError, match="valid BOM-free UTF-8"):
        import_eaf(location, relative, excerpt, speakers)


@pytest.mark.parametrize(
    "declaration",
    (
        '<?xml version="1.0" encoding="UTF-16"?>',
        "<?XmL version='1.0' EnCoDiNg = 'uTf-16'?>",
        '  <?xml\n version = "1.0"\n encoding \t = \t "UTF-16" ?>',
    ),
)
def test_rejects_bom_free_utf8_bytes_declaring_non_utf8(tmp_path: Path, declaration: str) -> None:
    original = _eaf().decode("utf-8")
    data = (declaration + original[original.index("?>") + 2 :]).encode("utf-8")
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    with pytest.raises(ValueError, match="valid BOM-free UTF-8"):
        import_eaf(location, relative, excerpt, speakers)


@pytest.mark.parametrize(
    "attribute",
    (
        'MEDIA_URL="file:///private/audio.wav"',
        'MEDIA_URL="http://example.invalid/audio.wav"',
        'MEDIA_URL="HTTPS://example.invalid/audio.wav"',
        'MEDIA_URL="smb://server/share/audio.wav"',
        'RELATIVE_MEDIA_URL="//server/share/audio.wav"',
        'RELATIVE_MEDIA_URL="\\\\server\\share\\audio.wav"',
        'RELATIVE_MEDIA_URL="\\\\?\\C:\\audio.wav"',
        'RELATIVE_MEDIA_URL="C:/private/audio.wav"',
        'RELATIVE_MEDIA_URL="/private/audio.wav"',
        'RELATIVE_MEDIA_URL="audio/canonical/clip.wav:stream"',
        'RELATIVE_MEDIA_URL="../../outside/clip.wav"',
    ),
)
def test_rejects_media_uris_schemes_and_unsafe_paths(tmp_path: Path, attribute: str) -> None:
    data = _eaf(media_attribute=attribute)
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    with pytest.raises(ValueError, match="unsafe media descriptor") as error:
        import_eaf(location, relative, excerpt, speakers)

    assert "example.invalid" not in str(error.value)
    assert "private" not in str(error.value)


def test_rejects_hidden_media_source_uri(tmp_path: Path) -> None:
    data = _eaf(
        media_attribute=(
            'RELATIVE_MEDIA_URL="audio/canonical/missing.wav" '
            'EXTRACTED_FROM="file:///private/source.wav"'
        )
    )
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    with pytest.raises(ValueError, match="unsafe media descriptor") as error:
        import_eaf(location, relative, excerpt, speakers)

    assert "source.wav" not in str(error.value)


def test_does_not_dereference_safe_relative_media_descriptor(tmp_path: Path) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)

    # The synthetic media target intentionally does not exist.
    assert import_eaf(location, relative, excerpt, speakers)


def test_allows_confined_parent_media_path_without_dereferencing_it(tmp_path: Path) -> None:
    data = _eaf(media_attribute='RELATIVE_MEDIA_URL="../audio/canonical/missing.wav"')
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    assert import_eaf(location, relative, excerpt, speakers)


def test_preserves_absolute_meeting_timestamps_for_excerpt_annotations(tmp_path: Path) -> None:
    data = _eaf(time_slots=(("ts1", 10_100), ("ts2", 10_700)))
    location, relative, excerpt, speakers = _fixture(tmp_path, data, excerpt_start_ms=10_000)

    segment = import_eaf(location, relative, excerpt, speakers)[0]

    assert segment.start_ms == 10_100
    assert segment.end_ms == 10_700


def test_rejects_missing_time_slot_unknown_tier_and_same_speaker_overlap(
    tmp_path: Path,
) -> None:
    cases = (
        _eaf(time_slots=(("ts1", 100),)),
        _eaf(annotations=(("private_unknown_tier", "ts1", "ts2", "secret"),)),
        _eaf(
            annotations=(
                ("speaker_a", "ts1", "ts3", "một"),
                ("speaker_a", "ts2", "ts4", "hai"),
            ),
            time_slots=(("ts1", 0), ("ts2", 100), ("ts3", 300), ("ts4", 400)),
        ),
    )
    expected = ("time-slot relationship", "unknown speaker tier", "same-speaker overlap")
    for index, (data, message) in enumerate(zip(cases, expected, strict=True)):
        case_root = tmp_path / f"case-{index}"
        case_root.mkdir()
        location, relative, excerpt, speakers = _fixture(case_root, data)

        with pytest.raises(ValueError, match=message) as error:
            import_eaf(location, relative, excerpt, speakers)

        assert "secret" not in str(error.value)
        assert "private_unknown_tier" not in str(error.value)


def test_requires_excerpt_owned_annotation_path_hash_and_speaker_scope(tmp_path: Path) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)

    with pytest.raises(ValueError, match="annotation path"):
        import_eaf(location, PurePosixPath("annotations/other.eaf"), excerpt, speakers)
    with pytest.raises(ValueError, match="annotation checksum"):
        import_eaf(
            location,
            relative,
            excerpt.model_copy(update={"annotation_sha256": "sha256:" + "f" * 64}),
            speakers,
        )
    with pytest.raises(ValueError, match="speaker scope"):
        import_eaf(
            location,
            relative,
            excerpt,
            (speakers[0].model_copy(update={"meeting_id": "another_meeting"}),),
        )


def test_import_marks_unk_and_non_speech_as_distinct_unscorable_records(
    tmp_path: Path,
) -> None:
    data = _eaf(
        annotations=(
            ("speaker_a", "ts1", "ts2", "[UNK]"),
            ("speaker_b", "ts3", "ts4", "[noise]"),
        ),
        time_slots=(("ts1", 0), ("ts2", 100), ("ts3", 200), ("ts4", 300)),
    )
    location, relative, excerpt, speakers = _fixture(tmp_path, data)

    unknown, non_speech = import_eaf(location, relative, excerpt, speakers)

    assert unknown.uncertainty == "unscorable"
    assert unknown.scorable is False
    assert unknown.non_speech_event is None
    assert non_speech.uncertainty == "certain"
    assert non_speech.scorable is False
    assert non_speech.non_speech_event == "noise"


def _write_cli_inputs(
    location: ValidatedPrivateLocation,
    excerpt: ExcerptRecord,
    speakers: tuple[SpeakerRecord, ...],
) -> None:
    root = location.root
    manifests = root / "manifests"
    manifests.mkdir()
    (manifests / "excerpts.jsonl").write_text(
        json.dumps(excerpt.model_dump(mode="json"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (manifests / "speakers.jsonl").write_text(
        "".join(
            json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n"
            for record in speakers
        ),
        encoding="utf-8",
    )
    (manifests / "meetings.jsonl").write_bytes(b"synthetic meeting input\n")
    (root / "dataset.json").write_bytes(b"synthetic dataset input\n")
    (root / "audio" / "canonical").mkdir(parents=True)
    (root / "audio" / "canonical" / "input.wav").write_bytes(b"synthetic audio input")


def _cli_arguments(
    location: ValidatedPrivateLocation,
    relative: PurePosixPath,
    excerpt: ExcerptRecord,
    output: str,
) -> list[str]:
    return [
        "--private-root",
        str(location.root),
        "--repository-root",
        str(location.repository_root),
        "--meeting-id",
        excerpt.meeting_id,
        "--excerpt-id",
        excerpt.excerpt_id,
        "--eaf",
        relative.as_posix(),
        "--output",
        output,
    ]


@pytest.mark.parametrize(
    "output",
    ("manifests/segments.jsonl", "generated/segments.jsonl", "generated/nested/segments.jsonl"),
)
def test_cli_imports_only_to_canonical_or_generated_atomic_jsonl_output(
    tmp_path: Path, output: str
) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)
    _write_cli_inputs(location, excerpt, speakers)

    result = main(_cli_arguments(location, relative, excerpt, output))

    assert result == 0
    payload = location.read_text(PurePosixPath(output))
    assert json.loads(payload)["segment_id"] == "excerpt_001_segment_000001"
    assert not tuple((location.root / PurePosixPath(output).parent).glob("*.tmp"))


@pytest.mark.parametrize(
    ("output", "protected_input"),
    (
        ("annotations/synthetic.eaf", "annotations/synthetic.eaf"),
        ("manifests/meetings.jsonl", "manifests/meetings.jsonl"),
        ("manifests/excerpts.jsonl", "manifests/excerpts.jsonl"),
        ("manifests/speakers.jsonl", "manifests/speakers.jsonl"),
        ("dataset.json", "dataset.json"),
        ("audio/canonical/input.wav", "audio/canonical/input.wav"),
        ("reports/private/segments.jsonl", None),
    ),
)
def test_cli_rejects_private_inputs_and_non_generated_outputs_without_writing(
    tmp_path: Path, output: str, protected_input: str | None
) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)
    _write_cli_inputs(location, excerpt, speakers)
    before = (
        location.read_bytes(PurePosixPath(protected_input)) if protected_input is not None else None
    )

    result = main(_cli_arguments(location, relative, excerpt, output))

    assert result == 2
    if protected_input is not None:
        assert location.read_bytes(PurePosixPath(protected_input)) == before
    else:
        assert not (location.root / output).exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows case aliases are platform-specific")
def test_cli_rejects_windows_case_alias_of_private_input_without_writing(tmp_path: Path) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)
    _write_cli_inputs(location, excerpt, speakers)
    protected = PurePosixPath("manifests/excerpts.jsonl")
    before = location.read_bytes(protected)

    result = main(_cli_arguments(location, relative, excerpt, "MANIFESTS/EXCERPTS.JSONL"))

    assert result == 2
    assert location.read_bytes(protected) == before


def test_cli_rejects_eaf_alias_inside_allowed_generated_boundary(tmp_path: Path) -> None:
    location, original_relative, excerpt, speakers = _fixture(tmp_path)
    generated_eaf = PurePosixPath("generated/source.eaf")
    location.create_output_directory(generated_eaf.parent)
    eaf_bytes = location.read_bytes(original_relative)
    (location.root / generated_eaf).write_bytes(eaf_bytes)
    excerpt = excerpt.model_copy(update={"annotation_path": generated_eaf.as_posix()})
    _write_cli_inputs(location, excerpt, speakers)
    before = location.read_bytes(generated_eaf)

    result = main(_cli_arguments(location, generated_eaf, excerpt, generated_eaf.as_posix()))

    assert result == 2
    assert location.read_bytes(generated_eaf) == before


def test_cli_canonical_manifest_upserts_excerpts_and_reimport_is_idempotent(
    tmp_path: Path,
) -> None:
    location, first_path, first_excerpt, speakers = _fixture(tmp_path)
    second_path = PurePosixPath("annotations/synthetic-second.eaf")
    second_data = _eaf(time_slots=(("ts1", 1_200_100), ("ts2", 1_200_700)))
    (location.root / second_path).write_bytes(second_data)
    second_excerpt = first_excerpt.model_copy(
        update={
            "excerpt_id": "excerpt_002",
            "start_ms": 1_200_000,
            "end_ms": 2_400_000,
            "annotation_path": second_path.as_posix(),
            "annotation_sha256": _digest(second_data),
        }
    )
    _write_cli_inputs(location, first_excerpt, speakers)
    excerpts_path = location.root / "manifests" / "excerpts.jsonl"
    excerpts_path.write_text(
        "".join(
            json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n"
            for record in (first_excerpt, second_excerpt)
        ),
        encoding="utf-8",
    )
    canonical_output = "manifests/segments.jsonl"

    assert main(_cli_arguments(location, first_path, first_excerpt, canonical_output)) == 0
    assert main(_cli_arguments(location, second_path, second_excerpt, canonical_output)) == 0
    after_second = location.read_bytes(PurePosixPath(canonical_output))
    records = [json.loads(line) for line in after_second.decode("utf-8").splitlines()]

    assert [record["excerpt_id"] for record in records] == ["excerpt_001", "excerpt_002"]

    assert main(_cli_arguments(location, first_path, first_excerpt, canonical_output)) == 0
    assert location.read_bytes(PurePosixPath(canonical_output)) == after_second


def test_cli_canonical_manifest_rejects_existing_duplicate_segment_ids(
    tmp_path: Path,
) -> None:
    location, relative, excerpt, speakers = _fixture(tmp_path)
    _write_cli_inputs(location, excerpt, speakers)
    canonical = PurePosixPath("manifests/segments.jsonl")
    arguments = _cli_arguments(location, relative, excerpt, canonical.as_posix())
    assert main(arguments) == 0
    record = location.read_bytes(canonical)
    duplicate_manifest = record + record
    (location.root / canonical).write_bytes(duplicate_manifest)

    result = main(arguments)

    assert result == 2
    assert location.read_bytes(canonical) == duplicate_manifest


def test_cli_parser_requires_the_private_import_contract() -> None:
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args([])
