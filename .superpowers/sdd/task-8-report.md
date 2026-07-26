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

Independent review identified missing NFC normalization, a stale partial VRAM peak after NVML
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

Independent re-review returned `READY`: all five findings were addressed and no new Critical or
Important issue was found.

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
