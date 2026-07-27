"""Versioned, overlap-safe real-meeting slice aggregation."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from vietmeet.evaluation.real_meeting.scoring import AccuracySummary, MeetingScore, aggregate_scores

DEFAULT_SLICE_CATEGORIES = (
    "domain",
    "capture_condition",
    "capture_facets",
    "speaker_count_bucket",
    "noise_level",
    "reverb_level",
    "overlap_level",
    "accent",
    "code_switch_level",
    "duration_bucket",
    "original_format",
)
_SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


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
        if (
            type(self.min_duration_ms) is not int
            or self.min_duration_ms != 1_800_000
            or type(self.min_meetings) is not int
            or self.min_meetings != 3
        ):
            raise ValueError("real-meeting-slices-v1 thresholds are frozen")
        if self.low_support_action not in {"mark_preliminary", "suppress"}:
            raise ValueError("low_support_action is invalid")
        if type(self.required_categories) is not tuple or (
            self.required_categories != DEFAULT_SLICE_CATEGORIES
        ):
            raise ValueError("real-meeting-slices-v1 categories are frozen")


@dataclass(frozen=True, slots=True)
class MeetingEvaluation:
    meeting_id: str
    duration_ms: int
    score: MeetingScore | None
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
        if self.score is not None and not isinstance(self.score, MeetingScore):
            raise TypeError("score must be a MeetingScore or None")
        if self.score is not None and self.score.meeting_id != self.meeting_id:
            raise ValueError("meeting evaluation and score identities must match")
        if not isinstance(self.slice_memberships, Mapping):
            raise TypeError("slice_memberships must be a mapping")
        if set(self.slice_memberships) != set(DEFAULT_SLICE_CATEGORIES):
            raise ValueError("slice categories must match real-meeting-slices-v1")
        normalized: dict[str, tuple[str, ...]] = {}
        for category, labels in self.slice_memberships.items():
            if type(labels) is not tuple:
                raise TypeError("slice labels must be immutable tuples")
            if (
                not labels
                or len(set(labels)) != len(labels)
                or any(
                    type(label) is not str
                    or label == "__all__"
                    or _SAFE_LABEL.fullmatch(label) is None
                    for label in labels
                )
            ):
                raise ValueError("slice labels must be unique bounded safe tokens")
            normalized[category] = labels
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
    scores = tuple(meeting.score for meeting in meetings if meeting.score is not None)
    frozen_failures = len(meetings) - len(scores)
    summary = (
        None
        if preliminary and policy.low_support_action == "suppress"
        else aggregate_scores(scores, frozen_failures=frozen_failures)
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
    identities = tuple((report.category, report.label) for report in reports)
    if len(identities) != len(set(identities)):
        raise RuntimeError("slice report identities must be unique")
    return tuple(reports)
