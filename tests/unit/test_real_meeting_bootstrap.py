import random

import pytest

from evaluation.real_meeting.bootstrap import cluster_bootstrap
from evaluation.real_meeting.reference import ScorableReference
from evaluation.real_meeting.schema import SegmentRecord
from evaluation.real_meeting.scoring import score_meeting


def _score(meeting_id: str, reference_text: str, hypothesis: str):
    segment = SegmentRecord(
        segment_id=f"segment_{meeting_id}",
        excerpt_id=f"excerpt_{meeting_id}",
        meeting_id=meeting_id,
        speaker_id="speaker_001",
        start_ms=0,
        end_ms=1_000,
        verbatim_text=reference_text,
        display_text=reference_text,
        normalized_text=reference_text,
        overlap_role="none",
        uncertainty="certain",
        scorable=True,
        review_state="adjudicated",
    )
    reference = ScorableReference(
        segments=(segment,),
        unscorable_segments=(),
        non_speech_segments=(),
        verbatim_text=reference_text,
        normalized_text=reference_text,
        semantic_normalized_text=reference_text,
    )
    return score_meeting(reference, hypothesis)


def _linear_percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def test_cluster_bootstrap_is_fixed_seed_deterministic_and_pools_counts() -> None:
    scores = (
        _score("short", "a", "a extra"),
        _score(
            "long",
            "one two three four five six seven eight nine",
            "one two three four five six seven eight nine",
        ),
        _score("middle", "x y", "x z"),
    )

    first = cluster_bootstrap(scores, repetitions=10_000, seed=7)
    second = cluster_bootstrap(scores, repetitions=10_000, seed=7)

    rng = random.Random(7)
    expected_rates = []
    for _ in range(10_000):
        sample = rng.choices(scores, k=len(scores))
        errors = sum(item.normalized_words.error_count for item in sample)
        units = sum(item.normalized_words.reference_units for item in sample)
        expected_rates.append(errors / units)

    assert first == second
    assert first.repetitions == 10_000
    assert first.seed == 7
    assert first.normalized_wer.lower == pytest.approx(_linear_percentile(expected_rates, 0.025))
    assert first.normalized_wer.upper == pytest.approx(_linear_percentile(expected_rates, 0.975))


@pytest.mark.parametrize(
    ("repetitions", "seed", "message"),
    ((0, 7, "repetitions"), (True, 7, "repetitions"), (10, True, "seed")),
)
def test_cluster_bootstrap_rejects_invalid_controls(repetitions, seed, message) -> None:
    score = _score("only", "a", "a")

    with pytest.raises(ValueError, match=message):
        cluster_bootstrap((score,), repetitions=repetitions, seed=seed)


def test_cluster_bootstrap_rejects_empty_and_duplicate_meeting_clusters() -> None:
    score = _score("same", "a", "a")

    with pytest.raises(ValueError, match="at least one"):
        cluster_bootstrap((), repetitions=10, seed=7)
    with pytest.raises(ValueError, match="meeting identities must be unique"):
        cluster_bootstrap((score, score), repetitions=10, seed=7)
