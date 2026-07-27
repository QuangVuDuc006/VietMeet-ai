"""Safe, deterministic ELAN EAF import for private real-meeting annotations."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Sequence
from pathlib import PurePosixPath

from vietmeet.evaluation.normalization import normalize_punctuation
from vietmeet.evaluation.real_meeting.hashing import sha256_bytes
from vietmeet.evaluation.real_meeting.privacy import ValidatedPrivateLocation
from vietmeet.evaluation.real_meeting.reference import assign_overlap_roles
from vietmeet.evaluation.real_meeting.schema import ExcerptRecord, SegmentRecord, SpeakerRecord

_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")
_UNSAFE_DECLARATION = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_ENCODING = re.compile(
    r"^\s*<\?xml\s+[^>]*\bencoding\s*=\s*(['\"])([^'\"]+)\1",
    re.IGNORECASE,
)
_SAFE_INTEGER = re.compile(r"^[0-9]+$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_NON_SPEECH = re.compile(r"^\[([^\[\]]+)\]$")
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _elements(root: ElementTree.Element, name: str) -> tuple[ElementTree.Element, ...]:
    return tuple(element for element in root.iter() if _local_name(element.tag) == name)


def _decode_xml(data: bytes) -> str:
    if any(data.startswith(bom) for bom in _BOMS):
        raise ValueError("ELAN annotation must be valid BOM-free UTF-8")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise ValueError("ELAN annotation must be valid BOM-free UTF-8") from None
    declaration = _XML_ENCODING.match(text)
    if declaration is not None and declaration.group(2).casefold() != "utf-8":
        raise ValueError("ELAN annotation must be valid BOM-free UTF-8")
    if _UNSAFE_DECLARATION.search(text):
        raise ValueError("ELAN annotation contains an unsafe XML declaration")
    return text


def _safe_relative_media_path(value: str, eaf_path: PurePosixPath) -> bool:
    if (
        not value
        or "%" in value
        or "\\" in value
        or ":" in value
        or "?" in value
        or "#" in value
        or _SCHEME.match(value)
    ):
        return False
    if value.startswith("/"):
        return False
    confined_parts = list(eaf_path.parent.parts)
    for part in value.split("/"):
        if part == ".":
            continue
        if part == "..":
            if not confined_parts:
                return False
            confined_parts.pop()
            continue
        if (
            not part
            or part.endswith((".", " "))
            or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED
        ):
            return False
        confined_parts.append(part)
    return bool(confined_parts)


def _validate_media(root: ElementTree.Element, eaf_path: PurePosixPath) -> None:
    for header in _elements(root, "HEADER"):
        media_file = header.attrib.get("MEDIA_FILE", "")
        if media_file and not _safe_relative_media_path(media_file, eaf_path):
            raise ValueError("ELAN annotation contains an unsafe media descriptor")
        time_units = header.attrib.get("TIME_UNITS")
        if time_units is not None and time_units != "milliseconds":
            raise ValueError("ELAN annotation must use millisecond time units")
    for descriptor in _elements(root, "MEDIA_DESCRIPTOR"):
        media_url = descriptor.attrib.get("MEDIA_URL", "")
        relative_url = descriptor.attrib.get("RELATIVE_MEDIA_URL", "")
        extracted_from = descriptor.attrib.get("EXTRACTED_FROM", "")
        if (
            media_url
            or extracted_from
            or (relative_url and not _safe_relative_media_path(relative_url, eaf_path))
        ):
            raise ValueError("ELAN annotation contains an unsafe media descriptor")


def _time_slots(root: ElementTree.Element) -> dict[str, int]:
    slots: dict[str, int] = {}
    for element in _elements(root, "TIME_SLOT"):
        slot_id = element.attrib.get("TIME_SLOT_ID")
        value = element.attrib.get("TIME_VALUE")
        if not slot_id or value is None or not _SAFE_INTEGER.fullmatch(value) or slot_id in slots:
            raise ValueError("ELAN annotation has an invalid time-slot relationship")
        slots[slot_id] = int(value)
    if not slots:
        raise ValueError("ELAN annotation has an invalid time-slot relationship")
    return slots


def _speaker_for_tier(
    tier: ElementTree.Element, speakers: dict[str, SpeakerRecord]
) -> SpeakerRecord:
    tier_id = tier.attrib.get("TIER_ID")
    participant = tier.attrib.get("PARTICIPANT")
    candidates = {value for value in (tier_id, participant) if value in speakers}
    if len(candidates) != 1:
        raise ValueError("ELAN annotation contains an unknown speaker tier")
    return speakers[candidates.pop()]


def _annotation_text(annotation: ElementTree.Element) -> str:
    values = tuple(
        element for element in annotation if _local_name(element.tag) == "ANNOTATION_VALUE"
    )
    if len(values) != 1:
        raise ValueError("ELAN annotation has an invalid aligned annotation")
    text = "".join(values[0].itertext()).strip()
    if not text:
        raise ValueError("ELAN annotation has an empty annotation value")
    return text


def import_eaf(
    location: ValidatedPrivateLocation,
    eaf_path: PurePosixPath,
    excerpt: ExcerptRecord,
    speakers: Sequence[SpeakerRecord],
) -> tuple[SegmentRecord, ...]:
    """Import one excerpt-owned EAF without resolving any linked media."""

    if not isinstance(eaf_path, PurePosixPath):
        raise TypeError("ELAN annotation path must use PurePosixPath")
    try:
        expected_path = PurePosixPath(excerpt.annotation_path)
    except (TypeError, ValueError):
        raise ValueError("excerpt annotation path is invalid") from None
    if eaf_path != expected_path:
        raise ValueError("ELAN annotation path does not match the excerpt contract")
    try:
        data = location.read_bytes(eaf_path)
    except (FileNotFoundError, ValueError):
        raise ValueError("ELAN annotation could not be read") from None
    if sha256_bytes(data) != excerpt.annotation_sha256:
        raise ValueError("ELAN annotation checksum does not match the excerpt contract")

    text = _decode_xml(data)
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        raise ValueError("ELAN annotation is malformed XML") from None
    if _local_name(root.tag) != "ANNOTATION_DOCUMENT":
        raise ValueError("ELAN annotation has an invalid document root")
    _validate_media(root, eaf_path)
    slots = _time_slots(root)

    speaker_map: dict[str, SpeakerRecord] = {}
    for speaker in speakers:
        if speaker.meeting_id != excerpt.meeting_id or speaker.speaker_id in speaker_map:
            raise ValueError("ELAN speaker scope does not match the excerpt contract")
        speaker_map[speaker.speaker_id] = speaker
    if not speaker_map:
        raise ValueError("ELAN speaker scope does not match the excerpt contract")

    raw_records: list[tuple[int, int, str, str, str]] = []
    annotation_ids: set[str] = set()
    for tier in _elements(root, "TIER"):
        speaker = _speaker_for_tier(tier, speaker_map)
        if _elements(tier, "REF_ANNOTATION"):
            raise ValueError("ELAN annotation must contain only aligned annotations")
        for annotation in _elements(tier, "ALIGNABLE_ANNOTATION"):
            annotation_id = annotation.attrib.get("ANNOTATION_ID")
            start_ref = annotation.attrib.get("TIME_SLOT_REF1")
            end_ref = annotation.attrib.get("TIME_SLOT_REF2")
            if (
                not annotation_id
                or annotation_id in annotation_ids
                or start_ref not in slots
                or end_ref not in slots
            ):
                raise ValueError("ELAN annotation has an invalid time-slot relationship")
            annotation_ids.add(annotation_id)
            start = slots[start_ref]
            end = slots[end_ref]
            if start < excerpt.start_ms or end <= start or end > excerpt.end_ms:
                raise ValueError("ELAN annotation has an invalid time-slot relationship")
            raw_records.append(
                (start, end, speaker.speaker_id, annotation_id, _annotation_text(annotation))
            )
    if not raw_records:
        raise ValueError("ELAN annotation does not contain aligned speaker annotations")

    segments: list[SegmentRecord] = []
    for index, (start, end, speaker_id, _annotation_id, verbatim) in enumerate(
        sorted(raw_records, key=lambda item: (item[0], item[1], item[2], item[3])), start=1
    ):
        bracketed = _NON_SPEECH.fullmatch(verbatim)
        is_unknown = verbatim.casefold() == "[unk]"
        non_speech_event = None
        if bracketed is not None and not is_unknown:
            non_speech_event = bracketed.group(1).strip().casefold()
            if not non_speech_event:
                raise ValueError("ELAN annotation has an invalid non-speech event")
        segments.append(
            SegmentRecord(
                segment_id=f"{excerpt.excerpt_id}_segment_{index:06d}",
                excerpt_id=excerpt.excerpt_id,
                meeting_id=excerpt.meeting_id,
                speaker_id=speaker_id,
                start_ms=start,
                end_ms=end,
                verbatim_text=verbatim,
                display_text=verbatim,
                normalized_text=normalize_punctuation(verbatim),
                overlap_role="none",
                uncertainty="unscorable" if is_unknown else "certain",
                scorable=not is_unknown and non_speech_event is None,
                non_speech_event=non_speech_event,
                review_state=excerpt.annotation_state,
            )
        )
    return assign_overlap_roles(segments)
