# Task 7 report — meeting pipeline diagnostics

## Scope

Implemented pure deterministic VAD-mask, persisted-timestamp, and ownership-seam diagnostics in
the three assigned modules, with one focused synthetic unit-test file per module. The only other
file is this coordination report. No production STT behavior was modified, and no real meeting
data was read or written.

## RED evidence

All three focused tests were created before any production module. The initial command was:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_vad_metrics.py tests\unit\test_real_meeting_timestamp_metrics.py tests\unit\test_real_meeting_seam_metrics.py -q
```

Exact result: exit 1 during collection, `3 errors in 0.25s`. Each error was the expected missing
feature failure:

- `ModuleNotFoundError: No module named 'evaluation.real_meeting.vad_metrics'`
- `ModuleNotFoundError: No module named 'evaluation.real_meeting.timestamp_metrics'`
- `ModuleNotFoundError: No module named 'evaluation.real_meeting.seam_metrics'`

The first implementation run was exit 1, `3 failed, 40 passed in 0.32s`. One failure proved that
transcript events must remain individual observations rather than being unioned before counting;
two proved that invalid but integer persisted timestamps must reach the existing validator rather
than fail during adapter construction. The minimal corrections preserved individual transcript
intervals and retained raw integer prediction boundaries for validation.

## Implemented contracts

- `TimeInterval` stores strict, nonnegative, increasing integer-millisecond half-open boundaries.
  `merge_intervals()` deterministically unions cross-speaker, overlapping, and touching speech
  intervals.
- `calculate_vad_metrics()` unions reference and prediction masks independently, subtracts the
  explicitly supplied `uncertainty` and `unscorable` masks, and reports scorable duration,
  reference/prediction speech duration, speech misses, verified-silence intrusions, their rates,
  correct/false `no_speech`, and individual transcript intervals wholly contained in verified
  silence.
- `calculate_timestamp_metrics()` adapts public `start_ms`/`end_ms` boundaries to the seconds
  fields expected by `evaluation.timestamps.validate_timestamps()`. It fixes duration tolerance at
  zero, adds strict non-integer-millisecond issues for booleans/floats/non-finite values, and
  removes only the validator's synthetic empty-segment issue for an explicit `no_speech` outcome
  with no predictions.
- Timestamp boundary MAE, median, and type-7 p95 are computed only from explicit, unique,
  monotonically ordered `SegmentAlignment` pairs. Alignment coverage is always emitted, including
  zero alignment and the empty-reference convention.
- `ownership_seams()` accepts the repository's actual `CanonicalWavChunkPlan` or
  `CanonicalWavWindow` contracts and derives integer-millisecond boundaries from adjacent
  ownership intervals. It contains no fixed chunk-duration or stride arithmetic. The canonical
  300-second/five-second-overlap plan produces `297500` and `592500` ms.
- `calculate_seam_metrics()` performs one deterministic global word alignment and pools exact
  edit counts into inside/outside partitions. Token midpoints at either edge of the explicit
  ±10,000 ms policy are inside. Inserted sequences that occur in the reference are duplicate
  events; deleted reference sequences are omission events. Only seam-local events contribute to
  duplicate/omission hourly rates, and rates divide by the supplied actual audio duration.
- Public durations, boundaries, seam positions, alignment indices, and token times use strict
  integer validation that rejects Python boolean aliases and float values. All tests are synthetic.

## GREEN and regression evidence

Focused command after the minimal corrections:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_vad_metrics.py tests\unit\test_real_meeting_timestamp_metrics.py tests\unit\test_real_meeting_seam_metrics.py -q
```

Exact result: exit 0, `43 passed in 0.17s`.

Focused tests plus the existing timestamp/chunking suites and Task 6 metric regressions:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_vad_metrics.py tests\unit\test_real_meeting_timestamp_metrics.py tests\unit\test_real_meeting_seam_metrics.py tests\unit\test_evaluation_timestamps.py tests\unit\test_stt_chunking.py tests\unit\test_evaluation_metrics.py tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py -q
```

Fresh final result: exit 0, `212 passed in 1.29s`.

Quality commands cover the exact six owned Python files plus the repository diff check:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check evaluation\real_meeting\vad_metrics.py evaluation\real_meeting\timestamp_metrics.py evaluation\real_meeting\seam_metrics.py tests\unit\test_real_meeting_vad_metrics.py tests\unit\test_real_meeting_timestamp_metrics.py tests\unit\test_real_meeting_seam_metrics.py
..\..\.venv\Scripts\python.exe -m ruff format --check evaluation\real_meeting\vad_metrics.py evaluation\real_meeting\timestamp_metrics.py evaluation\real_meeting\seam_metrics.py tests\unit\test_real_meeting_vad_metrics.py tests\unit\test_real_meeting_timestamp_metrics.py tests\unit\test_real_meeting_seam_metrics.py
git diff --check
```

After applying Ruff's mechanical formatting, exact results were exit 0: lint reported
`All checks passed!`, format reported `6 files already formatted`, and diff-check emitted no
whitespace errors.

## Limitations

These functions score explicit masks, alignments, tokens, and ownership snapshots only. The
current production backend still does not expose its primary bundled-VAD intervals; these metrics
must therefore remain `not_available: backend_does_not_expose_primary_vad_intervals` for real
production calls until the separate diagnostics integration contract supplies direct evidence.
Duplicate/omission events describe deterministic edit-alignment events, not a semantic phrase
detector. No real VAD, timestamp, seam, WER, or hourly-rate claim is made by this task.
