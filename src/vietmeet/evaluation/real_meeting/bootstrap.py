"""Deterministic meeting-cluster bootstrap confidence intervals."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from vietmeet.evaluation.metrics import EditStatistics
from vietmeet.evaluation.real_meeting.scoring import (
    AccuracyRates,
    MeetingScore,
    pool_edit_statistics,
    rates_from_counts,
    validate_meeting_scores,
)


@dataclass(frozen=True, slots=True)
class IntervalEstimate:
    point_estimate: float
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class ConfidenceInterval:
    repetitions: int
    seed: int
    confidence_level: float
    normalized_wer: IntervalEstimate
    normalized_cer: IntervalEstimate
    semantic_normalized_wer: IntervalEstimate
    semantic_normalized_cer: IntervalEstimate


def _percentile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    lower = ordered[lower_index]
    upper = ordered[upper_index]
    return lower + (upper - lower) * (position - lower_index)


def _pooled_rates(scores: Sequence[MeetingScore]) -> AccuracyRates:
    fields: tuple[str, ...] = (
        "normalized_words",
        "normalized_characters",
        "semantic_normalized_words",
        "semantic_normalized_characters",
    )
    pooled: list[EditStatistics] = [
        pool_edit_statistics([getattr(score, field) for score in scores]) for field in fields
    ]
    return rates_from_counts(*pooled)


def cluster_bootstrap(
    scores: Sequence[MeetingScore], repetitions: int, seed: int
) -> ConfidenceInterval:
    """Resample complete meetings and recompute pooled counts for every replicate."""

    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    validate_meeting_scores(scores, allow_empty=False)

    generator = random.Random(seed)
    samples: dict[str, list[float]] = {
        "normalized_wer": [],
        "normalized_cer": [],
        "semantic_normalized_wer": [],
        "semantic_normalized_cer": [],
    }
    for _ in range(repetitions):
        replicate = generator.choices(scores, k=len(scores))
        rates = _pooled_rates(replicate).as_dict()
        for metric_name, value in rates.items():
            samples[metric_name].append(value)

    point = _pooled_rates(scores).as_dict()
    intervals = {
        metric_name: IntervalEstimate(
            point_estimate=point[metric_name],
            lower=_percentile(values, 0.025),
            upper=_percentile(values, 0.975),
        )
        for metric_name, values in samples.items()
    }
    return ConfidenceInterval(
        repetitions=repetitions,
        seed=seed,
        confidence_level=0.95,
        **intervals,
    )
