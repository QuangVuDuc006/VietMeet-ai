"""Deterministic single-stream reference assembly for real meetings."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from evaluation.normalization import normalize_punctuation, normalize_semantic_numbers
from evaluation.real_meeting.schema import SegmentRecord


@dataclass(frozen=True, slots=True)
class ScorableReference:
    """A scoring stream plus intervals that must never act as scoring wildcards."""

    segments: tuple[SegmentRecord, ...]
    unscorable_segments: tuple[SegmentRecord, ...]
    non_speech_segments: tuple[SegmentRecord, ...]
    verbatim_text: str
    normalized_text: str
    semantic_normalized_text: str


def _scope(segment: SegmentRecord) -> tuple[str, str]:
    return segment.meeting_id, segment.excerpt_id


def _rank_key(segment: SegmentRecord) -> tuple[int, int, str]:
    return (
        segment.start_ms,
        -(segment.end_ms - segment.start_ms),
        segment.speaker_id,
    )


def _order_key(segment: SegmentRecord) -> tuple[str, str, int, int, str, str]:
    return (*_scope(segment), *_rank_key(segment), segment.segment_id)


def _stream_order_key(segment: SegmentRecord) -> tuple[str, int, int, str, str]:
    return (
        segment.meeting_id,
        segment.start_ms,
        segment.end_ms,
        segment.speaker_id,
        segment.segment_id,
    )


def _overlaps(first: SegmentRecord, second: SegmentRecord) -> bool:
    return first.start_ms < second.end_ms and second.start_ms < first.end_ms


def _group_id(members: Sequence[SegmentRecord]) -> str:
    identity = "\0".join(sorted(member.segment_id for member in members)).encode("utf-8")
    return "overlap_" + hashlib.sha256(identity).hexdigest()[:20]


def _require_globally_unique_segment_ids(segments: Sequence[SegmentRecord]) -> None:
    previously_seen: set[str] = set()
    for segment in segments:
        if segment.segment_id in previously_seen:
            raise ValueError("segment identifiers must be globally unique")
        previously_seen.add(segment.segment_id)


def _is_scorable_speech(segment: SegmentRecord) -> bool:
    return bool(
        segment.scorable
        and segment.uncertainty != "unscorable"
        and segment.non_speech_event is None
        and segment.verbatim_text.strip().casefold() != "[unk]"
    )


def assign_overlap_roles(segments: Sequence[SegmentRecord]) -> tuple[SegmentRecord, ...]:
    """Assign one primary per cross-speaker overlap using the frozen rank tuple."""

    _require_globally_unique_segment_ids(segments)
    ordered = tuple(sorted(segments, key=_order_key))
    grouped: dict[tuple[str, str], list[SegmentRecord]] = defaultdict(list)
    for segment in ordered:
        grouped[_scope(segment)].append(segment)

    updated: dict[str, SegmentRecord] = {}
    for records in grouped.values():
        for index, first in enumerate(records):
            for second in records[index + 1 :]:
                if first.speaker_id == second.speaker_id and _overlaps(first, second):
                    raise ValueError("ELAN annotations contain a same-speaker overlap")

        candidates = [segment for segment in records if _is_scorable_speech(segment)]
        for segment in records:
            if not _is_scorable_speech(segment):
                updated[segment.segment_id] = segment.model_copy(
                    update={
                        "overlap_role": "none",
                        "overlap_group_id": None,
                        "overlap_rank": None,
                    }
                )

        adjacency = {segment.segment_id: set() for segment in candidates}
        by_id = {segment.segment_id: segment for segment in candidates}
        for index, first in enumerate(candidates):
            for second in candidates[index + 1 :]:
                if first.speaker_id != second.speaker_id and _overlaps(first, second):
                    adjacency[first.segment_id].add(second.segment_id)
                    adjacency[second.segment_id].add(first.segment_id)

        visited: set[str] = set()
        for segment in candidates:
            if segment.segment_id in visited:
                continue
            pending = [segment.segment_id]
            component_ids: list[str] = []
            while pending:
                current = pending.pop()
                if current in visited:
                    continue
                visited.add(current)
                component_ids.append(current)
                pending.extend(adjacency[current] - visited)
            members = [by_id[segment_id] for segment_id in component_ids]
            if len(members) == 1:
                updated[segment.segment_id] = segment.model_copy(
                    update={
                        "overlap_role": "none",
                        "overlap_group_id": None,
                        "overlap_rank": None,
                    }
                )
                continue
            if max(member.start_ms for member in members) >= min(
                member.end_ms for member in members
            ):
                raise ValueError("ELAN annotations contain an ambiguous overlap component")
            ranked = sorted(members, key=_rank_key)
            overlap_group_id = _group_id(ranked)
            for rank, member in enumerate(ranked):
                updated[member.segment_id] = member.model_copy(
                    update={
                        "overlap_role": "primary" if rank == 0 else "secondary",
                        "overlap_group_id": overlap_group_id,
                        "overlap_rank": rank,
                    }
                )

    return tuple(sorted(updated.values(), key=_order_key))


def assemble_meeting_reference(segments: Sequence[SegmentRecord]) -> ScorableReference:
    """Build the primary stream and normalize only after concatenating its text."""

    _require_globally_unique_segment_ids(segments)
    ordered = tuple(sorted(segments, key=_stream_order_key))
    unknown_ids = {
        segment.segment_id
        for segment in ordered
        if segment.verbatim_text.strip().casefold() == "[unk]"
    }
    non_speech = tuple(
        segment
        for segment in ordered
        if segment.non_speech_event is not None and segment.segment_id not in unknown_ids
    )
    unscorable = tuple(
        segment
        for segment in ordered
        if (segment.non_speech_event is None or segment.segment_id in unknown_ids)
        and (
            not segment.scorable
            or segment.uncertainty == "unscorable"
            or segment.segment_id in unknown_ids
        )
    )
    excluded_ids = {
        *(segment.segment_id for segment in non_speech),
        *(segment.segment_id for segment in unscorable),
    }
    scorable = tuple(
        segment
        for segment in ordered
        if segment.segment_id not in excluded_ids and segment.overlap_role in {"none", "primary"}
    )
    verbatim_text = " ".join(
        segment.verbatim_text.strip() for segment in scorable if segment.verbatim_text.strip()
    )
    return ScorableReference(
        segments=scorable,
        unscorable_segments=unscorable,
        non_speech_segments=non_speech,
        verbatim_text=verbatim_text,
        normalized_text=normalize_punctuation(verbatim_text),
        semantic_normalized_text=normalize_semantic_numbers(verbatim_text),
    )
