# Task 8 report — performance metrics and resource sampling

## Scope and result

Implemented only the Task 8 measurement framework and synthetic unit coverage:

- `evaluation/real_meeting/performance_metrics.py`
- `tests/unit/test_real_meeting_performance_metrics.py`
- `.superpowers/sdd/task-8-report.md`

The public contract provides immutable performance observations/summaries, canonical prediction
digests and determinism reports, strict RTF calculation, and a context-managed process resource
sampler. No real audio, meeting records, prediction content, private paths, or measured hardware
results were used or committed.

## TDD evidence

### Initial RED

The focused test file was created before the production module. Command:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

Result: exit 1 during collection with the expected missing-feature error:

```text
ModuleNotFoundError: No module named 'evaluation.real_meeting.performance_metrics'
1 error in 8.70s
```

The first implementation run exposed an environment-bound eager import of `psutil`: exit 1 with
`ModuleNotFoundError: No module named 'psutil'`. The default process constructor was moved behind a
lazy dependency boundary; injected synthetic process collectors then exercise this module without
claiming or requiring a host measurement.

### Initial GREEN

Command:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

Result: exit 0, `10 passed in 0.05s`.

### Review remediation RED/GREEN

An internal pre-controller review identified missing NFC normalization, a stale partial VRAM peak after NVML
failure, swallowed background RSS failure, non-exact repetition IDs, and missing NVML cleanup when
initial context entry failed. Tests were added before the corresponding fixes.

The remediation RED command was the same focused pytest command. After adding only the new public
exception type needed for collection, the behavioral result was exit 1, `5 failed, 9 passed in
0.26s`. The failures matched all five unimplemented review findings.

After the minimal fixes, the focused GREEN result was exit 0, `14 passed in 0.08s`. A final fresh
focused verification reported exit 0, `14 passed in 0.07s`.

## Implemented behavior

- Strictly rejects booleans, non-finite numbers, and nonpositive measured durations; zero audio
  duration raises instead of fabricating an RTF.
- Requires successful meetings to have exact repetitions `{0, 1, 2}`, takes the median of all three
  repetitions, then reports type-7 p50/p90/maximum values.
- Computes duration-weighted corpus RTF from per-meeting median STT wall time. A failure in any
  repetition excludes the complete meeting from latency and RTF while retaining its stable
  synthetic meeting ID and count.
- Preserves the distinct timing names `model_call_seconds`, `stt_wall_seconds`, and
  `job_e2e_seconds` in both observation and summary contracts.
- Samples monotonic nanoseconds, aggregate root plus recursively collected child RSS, and optional
  per-process NVML VRAM. Missing or failed NVML yields `None` plus a structured safe reason and the
  `benchmark-gpu` optional-extra name, never a fabricated zero or partial peak.
- Starts a daemon sampler and guarantees stop/join and collector cleanup on normal exit, body
  exception, and initial-entry failure. Required process sampling failures are surfaced rather than
  silently publishing a stale peak.
- Hashes ordered predictions with the repository's finite, key-sorted, compact UTF-8 NFC canonical
  JSON. Execution clocks, resource metadata, private paths, and creation timestamps are removed;
  transcript text, sequence order, and prediction timestamps remain hash-significant.

## Regression and quality verification

Related real-meeting command:

```powershell
$realMeetingTests = Get-ChildItem 'tests/unit' -Filter 'test_real_meeting_*.py' |
    ForEach-Object { $_.FullName }
pytest -q @realMeetingTests
```

Result: exit 0, `417 passed in 15.60s`.

Final focused quality commands:

```powershell
ruff check evaluation/real_meeting/performance_metrics.py tests/unit/test_real_meeting_performance_metrics.py
ruff format --check evaluation/real_meeting/performance_metrics.py tests/unit/test_real_meeting_performance_metrics.py
```

Results: exit 0, `All checks passed!`; exit 0, `2 files already formatted`.

The internal pre-controller recheck found no additional issue at that point. It was not a
controller review or final acceptance gate; controller review subsequently opened Fix Round 1
below.

## Self-review

- The asymmetric three-run fixture distinguishes median from mean; duration weights distinguish
  corpus RTF from an unweighted average; four meeting values independently pin type-7 p50/p90/max.
- Failure tests prove complete-meeting exclusion, exact repetition identity, background failure
  visibility, exception-safe join, initial-entry cleanup, and null VRAM after a partial collector
  failure.
- Digest mutations prove NFC equivalence is stable while transcript changes, prediction timestamp
  changes, and sequence reordering remain observable.
- The implementation remains one cohesive module because the approved Task 8 interface explicitly
  colocates performance aggregation, determinism digests, and resource sampling. No unrelated
  production code or dependency declarations were changed.

## Limitations and claim boundary

- Every fixture and identifier is deliberately synthetic. These tests establish framework behavior
  only; they do not establish real-meeting accuracy, latency, RTF, RAM, VRAM, GPU, or determinism.
- The host test interpreter did not provide `psutil`, and no NVIDIA/NVML hardware path was exercised.
  Runtime collection therefore still requires environment-specific verification with the declared
  base dependency and optional `benchmark-gpu` extra.
- The sampler treats required process-tree collection failure as an explicit invalid measurement;
  it does not fabricate or extrapolate missing RSS samples.

## Controller Fix Round 1 — exact determinism runs and typed prediction projection

The observability controller review found two Important defects in commit `ec7c0f6`: determinism
comparison accepted incomplete or arbitrary repetitions, and its recursive metadata denylist could
allow unlisted execution metadata to alter the digest. The fix is intentionally confined to Task 8
code/tests and this report.

### RED evidence

Tests were changed before the production projection. The first focused run failed during collection
with exit 1 because the new public `CanonicalPrediction` type did not exist:

```text
ImportError: cannot import name 'CanonicalPrediction'
1 error in 0.25s
```

After adding only typed dataclass shells so every behavior test could collect, the same command:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

failed at exit 1 with `12 failed, 20 passed in 0.33s`. The failures covered changing
`worker_pid`/GPU/creation-clock/URI/unknown metadata, five missing or ambiguous prediction shapes,
empty/single/two/wrong-ID/extra digest runs, and missing typed-projection integration.

### Fix and GREEN evidence

- `CanonicalPrediction` now allowlists the actual content fields of
  `services.stt.contracts.FinalTranscriptionResult`: outcome, language, language probability, and
  ordered segments containing sequence number, start/end time, text, and confidence.
- Mapping projection requires the complete transcript-result structure, validates types/ranges and
  outcome/segment relationships, accepts exactly one of `start_time/end_time`, `start/end`, or
  `start_ms/end_ms`, and canonicalizes all three to seconds. Every unknown key is excluded, including
  worker PID, GPU device, monotonic/creation clocks, meeting identity, paths, and URI-style sources.
- `PredictionDigest.from_prediction` accepts either the immutable typed projection or a strict
  mapping projection for one result. Meeting grouping remains a Task 10 runner responsibility;
  private meeting identity is not part of prediction content.
- `compare_prediction_hashes` requires exactly three unique digests with repetition IDs `{0, 1, 2}`
  before selecting repetition zero as its baseline.

Focused GREEN:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

Result: exit 0, `33 passed in 0.17s`.

Related real-meeting regression:

```powershell
$realMeetingTests = Get-ChildItem 'tests/unit' -Filter 'test_real_meeting_*.py' |
    ForEach-Object { $_.FullName }
pytest -q @realMeetingTests
```

Result: exit 0, `436 passed in 15.55s`.

### Fix-round limitations

- `FinalTranscriptionResult` has no speaker field, so this projection does not invent or hash one.
  If production later adds speaker attribution as prediction content, the versioned allowlist must
  be extended explicitly with regression tests.
- All values remain synthetic. This fix changes determinism framework behavior only and makes no
  real-meeting or real-hardware determinism claim.

Final fresh verification after report wording and metadata-mutation coverage: focused exit 0,
`33 passed in 0.16s`; related real-meeting exit 0, `436 passed in 17.05s`; Ruff check reported
`All checks passed!`; Ruff format check reported `2 files already formatted`; and
`git diff --check` reported no whitespace error (only the repository's LF-to-CRLF warning).

## Controller Fix Round 2 — direct production-result projection

QA found one remaining Important integration defect in commit `8685ce3`:
`PredictionDigest.from_prediction` accepted the local typed projection or a mapping, but rejected
the actual `services.stt.contracts.FinalTranscriptionResult` that Task 10 will receive. The deferred
resource-dataclass invariant finding was intentionally not changed in this round.

### RED evidence

The tests first constructed real `FinalTranscriptionResult`, `TranscriptSegment`, and
`TranscriptionOutcome` values. Command:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

Result: exit 1, `5 failed, 33 passed in 0.49s`. Every failure stopped at the same missing boundary:
the real production result was sent to `CanonicalPrediction.from_mapping` and rejected with
`ValueError: prediction must be an object`. The five cases covered inference-time invariance, text
mutation, timestamp mutation, segment-order mutation, and a real `NO_SPEECH` result.

### Minimal fix

- The performance module imports the dependency-light production contract directly. Import-order
  smoke tests loaded performance then contracts, and contracts then performance; both exited 0,
  confirming there is no import cycle.
- `CanonicalPrediction.from_transcription_result` accepts exactly `FinalTranscriptionResult` and
  allowlists only outcome enum value, language, language probability, and the ordered production
  segments' sequence number, timestamps, text, and confidence.
- Duration and inference seconds never enter the canonical projection. Arbitrary duck-typed objects
  remain rejected. Enum outcomes are projected through `.value`, and a real `NO_SPEECH` result with
  empty segments preserves the production contract.

### GREEN and regressions

Focused command:

```powershell
pytest -q tests/unit/test_real_meeting_performance_metrics.py
```

Result: exit 0, `38 passed in 0.12s`.

Related evaluation and STT contract consumers:

```powershell
$realMeetingTests = Get-ChildItem 'tests/unit' -Filter 'test_real_meeting_*.py' |
    ForEach-Object { $_.FullName }
pytest -q @realMeetingTests tests/unit/test_stt_chunking.py tests/unit/test_whisper_service.py
```

Result: exit 0, `611 passed in 23.28s`.

### Claim boundary

All test results and transcript objects are synthetic. This round verifies a typed integration
boundary only; it does not report or imply real-meeting performance or determinism results.

Final fresh verification after formatting and report update: focused exit 0, `38 passed in 0.23s`;
related exit 0, `611 passed in 27.20s`; Ruff check reported `All checks passed!`; Ruff format check
reported `2 files already formatted`; and `git diff --check` reported no whitespace error (only the
repository's LF-to-CRLF warning).
