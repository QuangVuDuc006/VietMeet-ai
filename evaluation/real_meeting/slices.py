"""Versioned, overlap-safe real-meeting slice aggregation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from evaluation.real_meeting.scoring import AccuracySummary, MeetingScore, aggregate_scores

DEFAULT_SLICE_CATEGORIES = (
    "domain",
    "primary_capture",
    "capture_facets",
    "speaker_count_bucket",
    "noise",
    "reverb",
    "overlap",
    "accent",
    "code_switch",
    "duration",
    "original_format",
)


@dataclass(frozen=True, slots=True)
class SlicePolicy:
    """Support policy v1: exact thresholds are publishable, lower support is flagged."""

    version: str = "real-meeting-slices-v1"
    min_duration_ms: int = 1_800_000
    min_meetings: int = 3
    low_support_action: Literal["mark_preliminary", "suppress"] = "mark_preliminary"
    required_categories: tuple[str, ...] = DEFAULT_SLICE_CATEGORIES

    def __post_init__(self) -> None:
        if self.version != "real-meeting-slices-v1":
            raise ValueError("unsupported slice policy version")
        for name, value in (
            ("min_duration_ms", self.min_duration_ms),
            ("min_meetings", self.min_meetings),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.low_support_action not in {"mark_preliminary", "suppress"}:
            raise ValueError("low_support_action is invalid")
        if (
            not isinstance(self.required_categories, tuple)
            or not self.required_categories
            or any(not isinstance(value, str) or not value for value in self.required_categories)
            or len(set(self.required_categories)) != len(self.required_categories)
        ):
            raise ValueError("required_categories must contain unique non-empty strings")


@dataclass(frozen=True, slots=True)
class MeetingEvaluation:
    meeting_id: str
    duration_ms: int
    score: MeetingScore
    slice_memberships: Mapping[str, tuple[str, ...]]

    def __post_init__(self) -> None:
        if not isinstance(self.meeting_id, str) or not self.meeting_id:
            raise ValueError("meeting_id must be a non-empty string")
        if (
            isinstance(self.duration_ms, bool)
            or not isinstance(self.duration_ms, int)
            or self.duration_ms < 1
        ):
            raise ValueError("duration_ms must be a positive integer")
        if not isinstance(self.score, MeetingScore):
            raise TypeError("score must be a MeetingScore")
        if self.score.meeting_id != self.meeting_id:
            raise ValueError("meeting evaluation and score identities must match")
        if not isinstance(self.slice_memberships, Mapping):
            raise TypeError("slice_memberships must be a mapping")
        normalized: dict[str, tuple[str, ...]] = {}
        for category, labels in self.slice_memberships.items():
            if not isinstance(category, str) or not category:
                raise ValueError("slice categories must be non-empty strings")
            if isinstance(labels, (str, bytes)) or not isinstance(labels, Sequence):
                raise TypeError("slice labels must be sequences of strings")
            unique_labels = tuple(dict.fromkeys(labels))
            if not unique_labels or any(
                not isinstance(label, str) or not label for label in unique_labels
            ):
                raise ValueError("slice labels must be non-empty strings")
            normalized[category] = unique_labels
        object.__setattr__(self, "slice_memberships", MappingProxyType(normalized))


@dataclass(frozen=True, slots=True)
class SliceReport:
    policy_version: str
    category: str
    label: str
    meeting_count: int
    duration_ms: int
    preliminary: bool
    summary: AccuracySummary | None


def _report(
    category: str,
    label: str,
    meetings: Sequence[MeetingEvaluation],
    policy: SlicePolicy,
) -> SliceReport:
    duration_ms = sum(meeting.duration_ms for meeting in meetings)
    preliminary = duration_ms < policy.min_duration_ms or len(meetings) < policy.min_meetings
    summary = (
        None
        if preliminary and policy.low_support_action == "suppress"
        else aggregate_scores(tuple(meeting.score for meeting in meetings), frozen_failures=0)
    )
    return SliceReport(
        policy_version=policy.version,
        category=category,
        label=label,
        meeting_count=len(meetings),
        duration_ms=duration_ms,
        preliminary=preliminary,
        summary=summary,
    )


def build_slice_reports(
    meetings: Sequence[MeetingEvaluation], policy: SlicePolicy
) -> tuple[SliceReport, ...]:
    """Aggregate independent slice memberships without adding overlapping rows."""

    if isinstance(meetings, (str, bytes)) or not isinstance(meetings, Sequence):
        raise TypeError("meetings must be a sequence")
    if not isinstance(policy, SlicePolicy):
        raise TypeError("policy must be a SlicePolicy")
    if not meetings:
        raise ValueError("at least one meeting evaluation is required")
    meeting_ids: set[str] = set()
    groups: dict[tuple[str, str], list[MeetingEvaluation]] = defaultdict(list)
    for meeting in meetings:
        if not isinstance(meeting, MeetingEvaluation):
            raise TypeError("meetings must contain MeetingEvaluation values")
        if meeting.meeting_id in meeting_ids:
            raise ValueError("meeting identities must be unique")
        meeting_ids.add(meeting.meeting_id)
        for category in policy.required_categories:
            if category not in meeting.slice_memberships:
                raise ValueError("meeting is missing a required slice category")
        for category, labels in meeting.slice_memberships.items():
            for label in labels:
                groups[(category, label)].append(meeting)

    reports = [_report("__overall__", "__all__", meetings, policy)]
    reports.extend(
        _report(category, label, grouped_meetings, policy)
        for (category, label), grouped_meetings in sorted(groups.items())
    )
    return tuple(reports)
