# Task 5A report — synthetic annotation agreement

## Scope

Implemented `compare_annotations()` and its immutable `AnnotationAgreement` result for synthetic
independent-annotation comparison. The change is limited to the agreement module, focused unit
tests, and this report. No real annotation, transcript, audio, or private benchmark input was read.

## RED evidence

The complete focused test file was created before production code. The required initial command:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_agreement.py -q
```

exited 1 during collection with
`ModuleNotFoundError: No module named 'evaluation.real_meeting.agreement'`: `1 error in 0.37s`.

Two later risk-driven regressions were also observed RED before their minimal fixes:

- Equal-cost matching used caller indices as its last tie-break. The isolated regression exited 1
  with one failed assertion because tag precision/recall/F1 changed after reversing input order.
- Quantizing active segments before determining concurrency made adjacent cross-speaker intervals
  look overlapping. The isolated regression exited 1 with one failed assertion: overlap precision
  was `0.0`, expected `1.0`.

## Behavior and conventions

- Matching is maximum-cardinality, one-to-one, and monotonic within exact
  `(meeting_id, excerpt_id, speaker_id)` streams. It then maximizes temporal overlap, minimizes
  aggregate boundary error, and resolves exact ties from stable record content rather than caller
  order. Only intervals with positive temporal intersection can match.
- Normalized WER and CER reuse Task 6 normalization/metric primitives. They are calculated in both
  directions; each symmetric result is their arithmetic mean. Unscorable records, `[UNK]`, and
  structured non-speech events are excluded from text streams.
- Start/end median and linearly interpolated p95 use only matched pairs. All four values are `None`
  when there are no pairs. Matching counts and left/right/symmetric coverage are always present;
  two empty sides have coverage `1.0`, while an empty side opposite a non-empty side has `0.0`.
- Non-speech tag precision treats left as reference and right as prediction. A wrong matched label
  contributes no true positive, while both labels remain in their respective denominators.
- Overlap masks contain frames intersecting actual concurrent scorable speech from distinct
  speakers. Exact interval intersection occurs before integer `ms // frame_ms` mask construction,
  so merely adjacent intervals never alias into overlap. Meeting and excerpt IDs remain part of
  every frame key.
- For tags and overlap masks, two empty sets produce precision/recall/F1 (and overlap IoU) of `1.0`.
  Any one-sided empty comparison deterministically produces `0.0` for all corresponding metrics.
- Review triggers are frozen as strict exceedances: symmetric normalized WER `> 0.05`, either
  boundary median `> 250 ms`, or either boundary p95 `> 750 ms`. Exact 5%, 250 ms, and 750 ms do
  not trigger; immediately greater values do.
- `frame_ms` rejects booleans, non-integers, zero, and negative values.

## GREEN and regression evidence

Final focused result after formatting:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_agreement.py -q
```

Result: exit 0, `25 passed in 0.14s`.

Fresh final agreement + Task 5 + reference/schema + Task 6 metric/normalization regression command:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_agreement.py tests\unit\test_real_meeting_elan.py tests\unit\test_real_meeting_reference.py tests\unit\test_real_meeting_schema.py tests\unit\test_evaluation_metrics.py tests\unit\test_evaluation_normalization.py -q
```

Result: exit 0, `131 passed in 1.94s`.

Quality commands:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check evaluation\real_meeting\agreement.py tests\unit\test_real_meeting_agreement.py
..\..\.venv\Scripts\python.exe -m ruff format --check evaluation\real_meeting\agreement.py tests\unit\test_real_meeting_agreement.py
git diff --cached --check
```

Ruff lint reported `All checks passed!`; Ruff format reported `2 files already formatted`.

## Residual risk

The agreement API is fully synthetic and deterministic, but its thresholds are workflow review
signals rather than evidence that the private 90-minute double-annotation milestone has occurred.
That human/data milestone remains incomplete until private evidence exists.
