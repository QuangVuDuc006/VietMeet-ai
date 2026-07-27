from dataclasses import FrozenInstanceError

import pytest

from vietmeet.stt.chunking import (
    MAX_PLANNED_WINDOWS,
    AmbiguousSegmentOverlapError,
    ChunkMergeError,
    merge_chunk_segments,
    merge_reconciled_chunk_segments,
    plan_chunks,
    plan_seam_reconciliation_bands,
    plan_wav_chunks,
    plan_wav_seam_reconciliation_bands,
)
from vietmeet.stt.contracts import (
    CANONICAL_WAV_FRAME_SECONDS,
    CanonicalWavChunkPlan,
    CanonicalWavWindow,
    ChunkPolicy,
    ChunkTranscriptionResult,
    ChunkTranscriptSegment,
    FinalTranscriptionResult,
    OwnershipInterval,
    TranscriptionOutcome,
    TranscriptSegment,
    VadPolicy,
)


def _chunk_result(
    window: CanonicalWavWindow,
    *segments: ChunkTranscriptSegment,
) -> ChunkTranscriptionResult:
    return ChunkTranscriptionResult(window=window, segments=tuple(segments))


def _segment(start: float, end: float, text: str, sequence: int = 0) -> ChunkTranscriptSegment:
    return ChunkTranscriptSegment(
        sequence_number=sequence,
        start_time=start,
        end_time=end,
        text=text,
    )


def test_policies_are_immutable_and_legacy_safe_by_default() -> None:
    vad = VadPolicy()
    chunk = ChunkPolicy()

    assert vad == VadPolicy(
        enabled=False,
        threshold=0.5,
        min_speech_duration_ms=0,
        min_silence_duration_ms=2000,
        speech_pad_ms=400,
    )
    assert chunk == ChunkPolicy(enabled=False, max_chunk_seconds=300, overlap_seconds=5)
    with pytest.raises(FrozenInstanceError):
        chunk.enabled = True  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_chunk_seconds": 0},
        {"max_chunk_seconds": -1},
        {"max_chunk_seconds": float("inf")},
        {"overlap_seconds": -0.1},
        {"overlap_seconds": 300},
        {"max_chunk_seconds": 10, "overlap_seconds": 10},
        {"max_chunk_seconds": 10, "overlap_seconds": float("nan")},
    ],
)
def test_chunk_policy_rejects_invalid_ranges(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        ChunkPolicy(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"threshold": -0.01},
        {"threshold": 1.01},
        {"threshold": float("nan")},
        {"min_speech_duration_ms": -1},
        {"min_silence_duration_ms": -1},
        {"speech_pad_ms": -1},
    ],
)
def test_vad_policy_rejects_invalid_ranges(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        VadPolicy(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("enabled", [0, 1, "false", None])
@pytest.mark.parametrize("policy_type", [VadPolicy, ChunkPolicy])
def test_policy_enabled_must_be_exactly_bool(
    enabled: object,
    policy_type: type[VadPolicy] | type[ChunkPolicy],
) -> None:
    with pytest.raises(ValueError):
        policy_type(enabled=enabled)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "factory",
    [
        lambda: VadPolicy(threshold=True),
        lambda: ChunkPolicy(max_chunk_seconds=True, overlap_seconds=0),
        lambda: ChunkPolicy(overlap_seconds=False),
    ],
)
def test_numeric_policy_fields_reject_bool(factory: object) -> None:
    with pytest.raises(ValueError):
        factory()  # type: ignore[operator]


def test_chunk_policy_rejects_effective_stride_below_one_canonical_frame() -> None:
    with pytest.raises(ValueError, match="stride"):
        ChunkPolicy(
            enabled=True,
            max_chunk_seconds=1.0,
            overlap_seconds=1.0 - CANONICAL_WAV_FRAME_SECONDS / 2,
        )


def test_near_equal_overlap_nontermination_reproduction_is_rejected() -> None:
    with pytest.raises(ValueError, match="stride"):
        ChunkPolicy(
            enabled=True,
            max_chunk_seconds=1.0,
            overlap_seconds=0.9999999999999999,
        )


def test_exactly_one_frame_stride_is_allowed_and_planning_terminates() -> None:
    policy = ChunkPolicy(
        enabled=True,
        max_chunk_seconds=1.0,
        overlap_seconds=1.0 - CANONICAL_WAV_FRAME_SECONDS,
    )

    windows = plan_chunks(2.0, policy)

    assert len(windows) == 16_001
    assert windows[0].start_seconds == 0.0
    assert windows[-1].start_seconds == pytest.approx(1.0)
    assert windows[-1].end_seconds == 2.0


def test_planner_accepts_exact_window_count_cap() -> None:
    assert MAX_PLANNED_WINDOWS >= 4 * 60 * 60

    windows = plan_chunks(
        float(MAX_PLANNED_WINDOWS),
        ChunkPolicy(enabled=True, max_chunk_seconds=1.0, overlap_seconds=0.0),
    )

    assert len(windows) == MAX_PLANNED_WINDOWS


def test_planner_rejects_window_count_above_cap_before_planning() -> None:
    with pytest.raises(ValueError, match="too many windows"):
        plan_chunks(
            float(MAX_PLANNED_WINDOWS + 1),
            ChunkPolicy(enabled=True, max_chunk_seconds=1.0, overlap_seconds=0.0),
        )


@pytest.mark.parametrize(
    ("frame_count", "sample_rate"),
    [
        (0, 16_000),
        (-1, 16_000),
        (1.0, 16_000),
        (True, 16_000),
        (1, 0),
        (1, -16_000),
        (1, 16_000.0),
        (1, False),
    ],
)
def test_frame_planner_requires_exact_positive_integer_source_metadata(
    frame_count: object,
    sample_rate: object,
) -> None:
    with pytest.raises(ValueError):
        plan_wav_chunks(  # type: ignore[arg-type]
            frame_count,
            sample_rate,
            ChunkPolicy(enabled=True),
        )


@pytest.mark.parametrize("policy", [ChunkPolicy(), ChunkPolicy(enabled=True)])
def test_frame_planner_returns_one_exact_plan_when_disabled_or_source_fits(
    policy: ChunkPolicy,
) -> None:
    (plan,) = plan_wav_chunks(80, 16_000, policy)

    assert isinstance(plan, CanonicalWavChunkPlan)
    assert (plan.start_frame, plan.end_frame) == (0, 80)
    assert (plan.window.start_seconds, plan.window.end_seconds) == (0.0, 80 / 16_000)
    assert plan.window.ownership == OwnershipInterval(
        0.0,
        80 / 16_000,
        includes_end=True,
    )


def test_frame_planner_has_no_zero_frame_tail_for_hostile_non_aligned_policy() -> None:
    policy = ChunkPolicy(
        enabled=True,
        max_chunk_seconds=6.451847413346684e-05,
        overlap_seconds=7.315925739872916e-07,
    )

    plans = plan_wav_chunks(80, 16_000, policy)

    assert all(plan.end_frame > plan.start_frame for plan in plans)
    assert plans[-1].end_frame == 80
    assert [(plan.start_frame, plan.end_frame) for plan in plans[-2:]] == [
        (76, 78),
        (78, 80),
    ]


def test_frame_planner_uses_exact_candidate_300_5_frame_boundaries() -> None:
    plans = plan_wav_chunks(
        610 * 16_000,
        16_000,
        ChunkPolicy(enabled=True),
    )

    assert [(plan.start_frame, plan.end_frame) for plan in plans] == [
        (0, 300 * 16_000),
        (295 * 16_000, 595 * 16_000),
        (590 * 16_000, 610 * 16_000),
    ]


def test_frame_planner_derives_midpoint_ownership_from_frame_indexes() -> None:
    plans = plan_wav_chunks(
        7,
        10,
        ChunkPolicy(enabled=True, max_chunk_seconds=0.3, overlap_seconds=0.1),
    )

    assert [(plan.start_frame, plan.end_frame) for plan in plans] == [
        (0, 3),
        (2, 5),
        (4, 7),
    ]
    assert [plan.window.ownership for plan in plans] == [
        OwnershipInterval(0.0, 0.25),
        OwnershipInterval(0.25, 0.45),
        OwnershipInterval(0.45, 0.7, includes_end=True),
    ]
    for point in (0.0, 0.249, 0.25, 0.449, 0.45, 0.7):
        assert sum(plan.window.ownership.contains(point) for plan in plans) == 1


def test_frame_planner_small_deterministic_grid_has_complete_bounded_coverage() -> None:
    sample_rate = 16_000
    policies = [
        ChunkPolicy(),
        ChunkPolicy(enabled=True, max_chunk_seconds=1 / sample_rate, overlap_seconds=0),
        ChunkPolicy(enabled=True, max_chunk_seconds=1.3 / sample_rate, overlap_seconds=0),
        ChunkPolicy(
            enabled=True,
            max_chunk_seconds=3.2 / sample_rate,
            overlap_seconds=1.1 / sample_rate,
        ),
        ChunkPolicy(enabled=True, max_chunk_seconds=0.0003, overlap_seconds=0.00007),
    ]

    for frame_count in (1, 2, 3, 7, 17, 80):
        for policy in policies:
            plans = plan_wav_chunks(frame_count, sample_rate, policy)

            assert 1 <= len(plans) <= MAX_PLANNED_WINDOWS
            assert plans[0].start_frame == 0
            assert plans[-1].end_frame == frame_count
            assert plans[0].window.ownership.start_seconds == 0.0
            assert plans[-1].window.ownership == OwnershipInterval(
                plans[-1].window.ownership.start_seconds,
                frame_count / sample_rate,
                includes_end=True,
            )
            for index, plan in enumerate(plans):
                assert plan.end_frame > plan.start_frame
                assert plan.window.sequence_number == index
                assert plan.window.start_seconds == plan.start_frame / sample_rate
                assert plan.window.end_seconds == plan.end_frame / sample_rate
                assert (
                    plan.window.duration_seconds < policy.max_chunk_seconds + 1 / sample_rate
                    or not policy.enabled
                )
                if index:
                    previous = plans[index - 1]
                    assert previous.start_frame < plan.start_frame <= previous.end_frame
                    assert previous.window.ownership.end_seconds == (
                        plan.window.ownership.start_seconds
                    )


def test_frame_planner_rejects_window_count_above_cap() -> None:
    with pytest.raises(ValueError, match="too many windows"):
        plan_wav_chunks(
            MAX_PLANNED_WINDOWS + 1,
            16_000,
            ChunkPolicy(
                enabled=True,
                max_chunk_seconds=CANONICAL_WAV_FRAME_SECONDS,
                overlap_seconds=0,
            ),
        )


@pytest.mark.parametrize(
    ("duration", "policy"),
    [
        (610.0, ChunkPolicy()),
        (300.0, ChunkPolicy(enabled=True)),
    ],
)
def test_disabled_or_short_audio_has_one_full_window(
    duration: float,
    policy: ChunkPolicy,
) -> None:
    (window,) = plan_chunks(duration, policy)

    assert (window.start_seconds, window.end_seconds) == (0.0, duration)
    assert window.ownership == OwnershipInterval(0.0, duration, includes_end=True)


def test_provisional_300_5_policy_plans_bounded_overlapping_windows() -> None:
    windows = plan_chunks(610.0, ChunkPolicy(enabled=True))

    assert [(window.start_seconds, window.end_seconds) for window in windows] == [
        (0.0, 300.0),
        (295.0, 595.0),
        (590.0, 610.0),
    ]
    assert all(window.duration_seconds <= 300 for window in windows)


def test_ownership_midpoints_cover_seams_exactly_once() -> None:
    windows = plan_chunks(610.0, ChunkPolicy(enabled=True))

    assert [window.ownership for window in windows] == [
        OwnershipInterval(0.0, 297.5),
        OwnershipInterval(297.5, 592.5),
        OwnershipInterval(592.5, 610.0, includes_end=True),
    ]
    for point in (0.0, 297.499, 297.5, 592.499, 592.5, 610.0):
        assert sum(window.ownership.contains(point) for window in windows) == 1


def test_merge_restores_absolute_offsets_from_original_audio() -> None:
    second = plan_chunks(610.0, ChunkPolicy(enabled=True))[1]

    merged = merge_chunk_segments(
        [_chunk_result(second, _segment(10.0, 12.0, "middle"))],
        duration_seconds=610.0,
    )

    assert [(segment.start_time, segment.end_time) for segment in merged] == [(305.0, 307.0)]


def test_merge_removes_normalized_duplicate_and_keeps_candidate_farthest_from_edge() -> None:
    first, second, _ = plan_chunks(610.0, ChunkPolicy(enabled=True))

    merged = merge_chunk_segments(
        [
            _chunk_result(first, _segment(296.0, 298.0, "  Xin\nCHAO ")),
            _chunk_result(second, _segment(2.0, 5.0, "xin chao")),
        ],
        duration_seconds=610.0,
    )

    assert [(segment.start_time, segment.end_time, segment.text) for segment in merged] == [
        (297.0, 300.0, "xin chao")
    ]


def test_merge_preserves_repeated_phrase_at_non_overlapping_times() -> None:
    (window,) = plan_chunks(20.0, ChunkPolicy(enabled=True))

    merged = merge_chunk_segments(
        [_chunk_result(window, _segment(1.0, 2.0, "yes"), _segment(10.0, 11.0, " YES "))],
        duration_seconds=20.0,
    )

    assert [segment.text for segment in merged] == ["yes", "YES"]


def test_merge_orders_deterministically_and_resequences() -> None:
    first, second, _ = plan_chunks(610.0, ChunkPolicy(enabled=True))

    merged = merge_chunk_segments(
        [
            _chunk_result(second, _segment(10.0, 11.0, "later", sequence=99)),
            _chunk_result(first, _segment(2.0, 3.0, "earlier", sequence=42)),
        ],
        duration_seconds=610.0,
    )

    assert [(segment.sequence_number, segment.text) for segment in merged] == [
        (0, "earlier"),
        (1, "later"),
    ]


def test_merge_clamps_absolute_timestamps_to_audio_duration() -> None:
    (window,) = plan_chunks(10.0, ChunkPolicy())

    merged = merge_chunk_segments(
        [_chunk_result(window, _segment(-1.0, 11.0, "bounded"))],
        duration_seconds=10.0,
    )

    assert (merged[0].start_time, merged[0].end_time) == (0.0, 10.0)


@pytest.mark.parametrize(
    ("raw_start", "raw_end", "expected_start", "expected_end"),
    [
        (-0.2, 0.05, 0.0, 0.05),
        (9.95, 10.2, 9.95, 10.0),
    ],
)
def test_merge_uses_clamped_midpoint_for_edge_ownership(
    raw_start: float,
    raw_end: float,
    expected_start: float,
    expected_end: float,
) -> None:
    (window,) = plan_chunks(10.0, ChunkPolicy())

    merged = merge_chunk_segments(
        [_chunk_result(window, _segment(raw_start, raw_end, "edge"))],
        duration_seconds=10.0,
    )

    assert [(segment.start_time, segment.end_time) for segment in merged] == [
        (expected_start, expected_end)
    ]


def test_merge_rejects_distinct_overlaps_beyond_timestamp_tolerance() -> None:
    (window,) = plan_chunks(10.0, ChunkPolicy())

    with pytest.raises(AmbiguousSegmentOverlapError) as caught:
        merge_chunk_segments(
            [
                _chunk_result(
                    window,
                    _segment(1.0, 3.0, "first"),
                    _segment(2.8, 4.0, "different"),
                )
            ],
            duration_seconds=10.0,
        )

    assert caught.value.overlap_seconds == pytest.approx(0.2)


def test_ambiguous_merge_preserves_all_conflicts_and_implicated_seams() -> None:
    first, second, third = plan_chunks(625.0, ChunkPolicy(enabled=True))

    with pytest.raises(AmbiguousSegmentOverlapError) as caught:
        merge_chunk_segments(
            [
                _chunk_result(first, _segment(12.31, 298.1, " Không hiểu sao ", sequence=2)),
                _chunk_result(
                    second,
                    _segment(
                        1.62,
                        299.19,
                        "Không hiểu sao, để chọn máy in, vì lượng ca khúc mới quá nhiều",
                        sequence=1,
                    ),
                ),
                _chunk_result(
                    third,
                    _segment(2.69, 28.43, "Vì lượng ca khúc mới quá nhiều", sequence=2),
                ),
            ],
            duration_seconds=625.0,
        )

    error = caught.value
    assert error.implicated_ownership_seams == (297.5, 592.5)
    assert [
        (conflict.left.chunk_sequence_number, conflict.right.chunk_sequence_number)
        for conflict in error.conflicts
    ] == [(0, 1), (1, 2)]
    assert [conflict.overlap_seconds for conflict in error.conflicts] == pytest.approx([1.48, 1.5])
    assert error.conflicts[0].left_normalized_text == "không hiểu sao"
    assert error.conflicts[0].right_normalized_text.startswith("không hiểu sao,")


def test_touching_seam_reconciliation_bands_are_combined_and_bounded() -> None:
    bands = plan_seam_reconciliation_bands(
        (1.0, 3.0, 9.5),
        context_seconds=1.0,
        duration_seconds=10.0,
    )

    assert [(band.start_seconds, band.end_seconds, band.implicated_seams) for band in bands] == [
        (0.0, 4.0, (1.0, 3.0)),
        (8.5, 10.0, (9.5,)),
    ]


def test_seam_bands_use_floor_ceil_frames_then_combine_frame_touching_regions() -> None:
    plans = plan_wav_seam_reconciliation_bands(
        (1.0, 1.21),
        context_seconds=0.1,
        frame_count=20,
        sample_rate=10,
    )

    assert len(plans) == 1
    assert (plans[0].start_frame, plans[0].end_frame) == (9, 14)
    assert (
        plans[0].band.start_seconds,
        plans[0].band.end_seconds,
        plans[0].band.implicated_seams,
    ) == (0.9, 1.4, (1.0, 1.21))


def test_reconciliation_replaces_only_conflict_participants_intersecting_bands() -> None:
    first, second = plan_chunks(
        3.0,
        ChunkPolicy(enabled=True, max_chunk_seconds=2.0, overlap_seconds=1.0),
    )
    primary = [
        _chunk_result(
            first,
            _segment(0.1, 0.3, "unrelated before", sequence=0),
            _segment(1.1, 1.8, "same utterance short", sequence=1),
        ),
        _chunk_result(
            second,
            _segment(0.4, 1.2, "same utterance expanded", sequence=0),
            _segment(1.4, 1.6, "unrelated after", sequence=1),
        ),
    ]
    with pytest.raises(AmbiguousSegmentOverlapError) as caught:
        merge_chunk_segments(primary, duration_seconds=3.0)
    band = plan_seam_reconciliation_bands(
        caught.value.implicated_ownership_seams,
        context_seconds=1.0,
        duration_seconds=3.0,
    )[0]
    secondary_window = CanonicalWavWindow(
        sequence_number=2,
        start_seconds=band.start_seconds,
        end_seconds=band.end_seconds,
        ownership=OwnershipInterval(
            band.start_seconds,
            band.end_seconds,
            includes_end=True,
        ),
    )

    reconciled = merge_reconciled_chunk_segments(
        primary,
        conflict_error=caught.value,
        seam_bands=(band,),
        secondary_results=(
            _chunk_result(
                secondary_window,
                _segment(0.8, 1.2, "canonical seam utterance"),
            ),
        ),
        duration_seconds=3.0,
    )

    assert [segment.text for segment in reconciled.segments] == [
        "unrelated before",
        "canonical seam utterance",
        "unrelated after",
    ]
    assert {
        (segment.chunk_sequence_number, segment.source_sequence_number)
        for segment in reconciled.removed_primary_candidates
    } == {(0, 1), (1, 0)}
    assert len(reconciled.inserted_secondary_candidates) == 1


def test_reconciliation_secondary_decode_replaces_new_material_primary_overlap() -> None:
    first, second = plan_chunks(
        3.0,
        ChunkPolicy(enabled=True, max_chunk_seconds=2.0, overlap_seconds=1.0),
    )
    primary = [
        _chunk_result(first, _segment(1.1, 1.8, "short first decode", sequence=0)),
        _chunk_result(
            second,
            _segment(0.4, 1.2, "expanded second decode", sequence=0),
            _segment(1.25, 1.5, "neighboring primary", sequence=1),
        ),
    ]
    with pytest.raises(AmbiguousSegmentOverlapError) as caught:
        merge_chunk_segments(primary, duration_seconds=3.0)
    band = plan_seam_reconciliation_bands(
        caught.value.implicated_ownership_seams,
        context_seconds=1.0,
        duration_seconds=3.0,
    )[0]
    secondary_window = CanonicalWavWindow(
        sequence_number=2,
        start_seconds=band.start_seconds,
        end_seconds=band.end_seconds,
        ownership=OwnershipInterval(
            band.start_seconds,
            band.end_seconds,
            includes_end=True,
        ),
    )

    reconciled = merge_reconciled_chunk_segments(
        primary,
        conflict_error=caught.value,
        seam_bands=(band,),
        secondary_results=(
            _chunk_result(
                secondary_window,
                _segment(0.8, 1.9, "authoritative secondary decode"),
            ),
        ),
        duration_seconds=3.0,
    )

    assert [segment.text for segment in reconciled.segments] == ["authoritative secondary decode"]
    assert {
        (segment.chunk_sequence_number, segment.source_sequence_number)
        for segment in reconciled.removed_primary_candidates
    } == {(0, 0), (1, 0), (1, 1)}


@pytest.mark.parametrize("second_start", [1.900000001, 1.9])
def test_merge_accepts_distinct_overlap_at_or_below_timestamp_tolerance(
    second_start: float,
) -> None:
    (window,) = plan_chunks(10.0, ChunkPolicy())

    merged = merge_chunk_segments(
        [
            _chunk_result(
                window,
                _segment(1.0, 2.0, "first"),
                _segment(second_start, 3.0, "second"),
            )
        ],
        duration_seconds=10.0,
    )

    assert [segment.text for segment in merged] == ["first", "second"]


def test_merge_rejects_decreasing_absolute_end_across_chunks() -> None:
    first, second = plan_chunks(
        3.0,
        ChunkPolicy(enabled=True, max_chunk_seconds=2.0, overlap_seconds=1.0),
    )

    with pytest.raises(ChunkMergeError, match="end timestamps must not decrease"):
        merge_chunk_segments(
            [
                _chunk_result(first, _segment(1.3, 1.6, "first")),
                _chunk_result(second, _segment(0.5, 0.55, "second")),
            ],
            duration_seconds=3.0,
        )


def test_material_nested_cross_chunk_overlap_is_routed_to_seam_reconciliation() -> None:
    first, second = plan_chunks(
        3.0,
        ChunkPolicy(enabled=True, max_chunk_seconds=2.0, overlap_seconds=1.0),
    )

    with pytest.raises(AmbiguousSegmentOverlapError) as caught:
        merge_chunk_segments(
            [
                _chunk_result(first, _segment(1.0, 1.9, "expanded first decode")),
                _chunk_result(second, _segment(0.5, 0.7, "short second decode")),
            ],
            duration_seconds=3.0,
        )

    assert caught.value.overlap_seconds == pytest.approx(0.2)
    assert caught.value.implicated_ownership_seams == (1.5,)


def test_merge_rejects_distinct_overlap_just_above_timestamp_tolerance() -> None:
    (window,) = plan_chunks(10.0, ChunkPolicy())

    with pytest.raises(AmbiguousSegmentOverlapError):
        merge_chunk_segments(
            [
                _chunk_result(
                    window,
                    _segment(1.0, 2.0, "first"),
                    _segment(1.899999999, 3.0, "second"),
                )
            ],
            duration_seconds=10.0,
        )


def test_final_result_contract_distinguishes_no_speech() -> None:
    result = FinalTranscriptionResult(
        outcome=TranscriptionOutcome.NO_SPEECH,
        language=None,
        language_probability=None,
        duration_seconds=12.0,
        segments=(),
        inference_seconds=0.2,
    )

    assert result.outcome is TranscriptionOutcome.NO_SPEECH
    assert result.segments == ()


def _final_segment() -> TranscriptSegment:
    return TranscriptSegment(
        sequence_number=0,
        start_time=0.0,
        end_time=1.0,
        text="speech",
    )


@pytest.mark.parametrize(
    ("outcome", "segments"),
    [
        (TranscriptionOutcome.NO_SPEECH, (_final_segment(),)),
        (TranscriptionOutcome.TRANSCRIBED, ()),
    ],
)
def test_final_result_requires_segments_to_match_outcome(
    outcome: TranscriptionOutcome,
    segments: tuple[TranscriptSegment, ...],
) -> None:
    with pytest.raises(ValueError):
        FinalTranscriptionResult(
            outcome=outcome,
            language=None,
            language_probability=None,
            duration_seconds=10.0,
            segments=segments,
            inference_seconds=0.1,
        )


@pytest.mark.parametrize("duration_seconds", [0.0, -1.0, float("nan"), float("inf")])
def test_final_result_requires_finite_positive_duration(duration_seconds: float) -> None:
    with pytest.raises(ValueError):
        FinalTranscriptionResult(
            outcome=TranscriptionOutcome.NO_SPEECH,
            language=None,
            language_probability=None,
            duration_seconds=duration_seconds,
            segments=(),
            inference_seconds=0.1,
        )


@pytest.mark.parametrize("inference_seconds", [-0.1, float("nan"), float("inf")])
def test_final_result_requires_finite_nonnegative_inference(inference_seconds: float) -> None:
    with pytest.raises(ValueError):
        FinalTranscriptionResult(
            outcome=TranscriptionOutcome.NO_SPEECH,
            language=None,
            language_probability=None,
            duration_seconds=10.0,
            segments=(),
            inference_seconds=inference_seconds,
        )


@pytest.mark.parametrize(
    "language_probability",
    [-0.1, 1.1, float("nan"), float("inf"), True],
)
def test_final_result_validates_optional_language_probability(
    language_probability: float,
) -> None:
    with pytest.raises(ValueError):
        FinalTranscriptionResult(
            outcome=TranscriptionOutcome.NO_SPEECH,
            language=None,
            language_probability=language_probability,
            duration_seconds=10.0,
            segments=(),
            inference_seconds=0.1,
        )


def test_final_result_rejects_non_enum_outcome() -> None:
    with pytest.raises(ValueError):
        FinalTranscriptionResult(
            outcome="no_speech",  # type: ignore[arg-type]
            language=None,
            language_probability=None,
            duration_seconds=10.0,
            segments=(),
            inference_seconds=0.1,
        )
