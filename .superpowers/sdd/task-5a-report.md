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

## Architect-gate remediation — bounded matching and unavailable alignment

### RED

All architect-gate regressions were added before the remediation implementation.

- The different-speaker and empty-input availability tests exited 1 with `2 failed in 0.40s`;
  both failures were the expected missing `alignment_available` attribute.
- The explicit stable-key regression exited 1 with `1 failed in 0.21s`; the expected
  `_stable_record_key` helper did not exist because matching still serialized full records.
- The original 500-by-500 sequential scalability regression exited 1 in `9.72s`. Peak traced
  allocation was `16,251,288` bytes, exceeding its 8 MiB bound and demonstrating retained
  path-tuple state rather than scalar DP state.

### Implementation

- Each scope preorders annotations by an explicit stable key containing only meeting, excerpt,
  speaker, start, end, and segment identity. Text, display/normalized representations, PII state,
  review state, and any future unrelated record fields cannot influence matching ties.
- Matching stores unsigned scalar match-count, overlap-duration, and boundary-error matrices plus
  a one-byte backpointer matrix. Exact score ties use fixed precedence after stable ordering:
  skip-left, then skip-right, then match. Matched pairs are reconstructed once after scoring; no DP
  cell stores or compares an accumulated path.
- The stable-key test changes unrelated record fields during an equal-score candidate tie and
  proves that both the explicit key and final agreement remain unchanged.
- The final stable scalability fixture uses 400 sequential segments per side. An isolated
  measurement recorded `3,411,486` peak bytes in `3.65s`, below its non-timing 6 MiB assertion.
- `alignment_available` is false only when at least one side contains matching candidates and no
  pair is found. Its separate `review_alignment_unavailable` reason forces `review_required=true`.
  Two empty sides remain available and do not require review. Partial alignment creates no new
  coverage trigger.
- Identical text/timing assigned to different speakers now reports zero WER/CER and zero matching
  coverage while correctly requiring review for unavailable alignment.
- Frozen triggers remain strict exceedances of symmetric normalized WER `> 0.05`, boundary median
  `> 250 ms`, and boundary p95 `> 750 ms`.

### GREEN and final verification

Focused agreement result: exit 0, `29 passed in 5.85s`.

Fresh agreement + Task 5 ELAN/reference/schema + Task 6 metrics/normalization command:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_agreement.py tests\unit\test_real_meeting_elan.py tests\unit\test_real_meeting_reference.py tests\unit\test_real_meeting_schema.py tests\unit\test_evaluation_metrics.py tests\unit\test_evaluation_normalization.py -q
```

Result: exit 0, `135 passed in 9.50s`.

Fresh quality results: Ruff lint reported `All checks passed!`; Ruff format reported
`2 files already formatted`; `git diff --check` exited 0 with only Git's LF-to-CRLF working-copy
warnings.
