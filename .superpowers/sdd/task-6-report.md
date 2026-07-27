# Task 6 report — real-meeting accuracy scoring

## Scope

Implemented meeting-level scoring, count-pooled aggregation, deterministic meeting-cluster
bootstrap intervals, explicit entity-span diagnostics, and versioned multi-label slice reports.
The change is limited to the three assigned modules, three focused unit-test files, and this
coordination report. Every test input is synthetic; no real meeting data was read or written.

## RED evidence

All three focused test files were created before any production module existed. The required
initial command was:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py -q
```

Exact result: exit 1 during collection, `3 errors in 0.49s`. The failures were the expected
missing-feature errors:

- `ModuleNotFoundError: No module named 'evaluation.real_meeting.scoring'`
- `ModuleNotFoundError: No module named 'evaluation.real_meeting.bootstrap'`
- `ModuleNotFoundError: No module named 'evaluation.real_meeting.slices'`

The first implementation run produced exit 1, `1 failed, 14 passed in 1.10s`. Exact S/D/I/H
counts were correct; the failing synthetic diagnostic fixture assumed a particular token deletion
inside a public jiwer equal-cost alignment. The fixture was split into unambiguous substitution,
deletion, and insertion cases without changing production behavior.

## Implemented contracts

- `score_meeting()` uses public `jiwer.process_words()` and `jiwer.process_characters()` directly.
  It computes punctuation-normalized and semantic-normalized counts and retains exact hits,
  substitutions, deletions, and insertions for both word and character modes.
- Every `MeetingScore` carries all four count pools plus normalized alignment events. This supports
  corpus micro rates from summed counts, while macro, median, and worst remain separate
  meeting-level summaries.
- The four canonical names remain exactly `normalized_wer`, `normalized_cer`,
  `semantic_normalized_wer`, and `semantic_normalized_cer`.
- Any positive `frozen_failures` value makes `AccuracySummary.headline_metrics` exactly `None`;
  successful meetings are never presented as a frozen-test headline subset.
- Error analysis deterministically reports top substitution pairs, top deleted tokens, repeated
  inserted sequences, and empty-hypothesis count. Empty hypotheses retain exact deletions.
- Entity scoring accepts only caller-supplied aligned `EntitySpanPair` values. It reports token
  accuracy and normalized span exact match. Precision, recall, and F1 are structured
  `not_available` values with the reason
  `hypothesis_entity_extractor_and_alias_lexicon_not_versioned`; no extractor or alias lexicon was
  invented.
- `cluster_bootstrap()` uses a local fixed-seed RNG, samples whole meeting clusters with
  replacement, recomputes all pooled counts on every replicate, and returns linearly interpolated
  95% intervals. The focused test independently reproduces all 10,000 normalized-WER replicates.
- Slice policy `real-meeting-slices-v1` freezes support boundaries at 30 minutes and three
  meetings. Equality is publishable; a slice is preliminary when duration is strictly below 30
  minutes or meeting count is strictly below three. The policy can retain preliminary metrics or
  suppress them explicitly.
- Slice memberships are category-to-label sequences, so every required category can be
  multi-label. Labels are de-duplicated within a meeting, identities are unique, and the overall
  row pools each meeting exactly once rather than adding overlapping slice rows.
- Public inputs reject invalid types, negative/boolean count controls, invalid durations, missing
  required categories, empty cluster sets, and duplicate meeting identities.

## GREEN and regression evidence

Focused result after correcting the ambiguous synthetic fixture:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py -q
```

Exact result: exit 0, `15 passed in 0.88s`.

Focused tests plus Task 6 normalization/metrics and Task 5 reference/agreement regressions:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py tests\unit\test_evaluation_normalization.py tests\unit\test_evaluation_metrics.py tests\unit\test_real_meeting_reference.py tests\unit\test_real_meeting_agreement.py -q
```

Fresh final result: exit 0, `89 passed in 5.56s`.

Quality commands:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check evaluation\real_meeting\scoring.py evaluation\real_meeting\bootstrap.py evaluation\real_meeting\slices.py tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py
..\..\.venv\Scripts\python.exe -m ruff format --check evaluation\real_meeting\scoring.py evaluation\real_meeting\bootstrap.py evaluation\real_meeting\slices.py tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py
git diff --check
```

Exact results: exit 0; Ruff reported `All checks passed!`; format reported `6 files already
formatted`; diff-check reported no whitespace errors.

## Limitations

Entity metrics intentionally require explicit aligned spans and cannot provide P/R/F1 until a
versioned hypothesis extractor and private alias lexicon exist. Bootstrap intervals measure
meeting-cluster sampling uncertainty only; they do not substitute for the incomplete private
360-minute adjudicated collection or frozen six-hour benchmark. No real accuracy claim is made.

## QA-review remediation — canonical emptiness, frozen policy, and stronger evidence

### RED

Every behavior change was preceded by an isolated failing regression.

- Canonical empty-hypothesis handling: exit 1, `1 failed in 0.31s`. Raw empty and whitespace-only
  hypotheses were recognized, but punctuation-only `...?!` normalized to an empty scoring stream
  while `empty_hypothesis` remained false.
- Frozen public v1 thresholds: exit 1, `4 failed in 0.47s`. Values immediately below and above
  both frozen support thresholds were accepted. A second strict-type regression exposed Python's
  numeric equality aliasing (`1800000.0 == 1800000`, `3.0 == 3`): exit 1,
  `2 failed, 4 passed in 0.38s`.
- Canonical entity reference: exit 1, `1 failed in 0.48s`. A punctuation-only reference entity was
  accepted even though it contained no token after the benchmark's punctuation normalization.

The requested statistical test strengthening required no production workaround: the existing
pooled-count implementation already satisfied a new three-meeting case with four distinct
normalized-WER results for corpus micro, meeting macro, median, and worst. The bootstrap test now
independently reconstructs lower and upper bounds for all four canonical metrics from the exact
10,000 fixed-seed meeting samples.

### GREEN behavior

- `empty_hypothesis` is now derived from `normalized_hypothesis == ""`. Raw empty, whitespace-only,
  and punctuation-only hypotheses are all counted, and aggregate `empty_transcript_count` is
  asserted as three.
- Public `real-meeting-slices-v1` accepts only the exact integer thresholds 1,800,000 ms and three
  meetings. Different values and equal-valued floats are rejected. Threshold equality remains
  publishable because preliminary support uses strict `<` comparisons.
- `EntitySpanPair` requires its reference span to contain at least one token after canonical
  punctuation normalization. An empty hypothesis remains valid and scores as entity deletion.
  Empty entity collections retain the explicit perfect empty-set token/span convention.
- Entity precision, recall, and F1 tests assert both structured `not_available` status and the exact
  reason `hypothesis_entity_extractor_and_alias_lexicon_not_versioned`.

Focused command:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py -q
```

Exact result: exit 0, `24 passed in 1.17s`.

Focused plus Task 6 normalization/metrics and Task 5 reference/agreement regressions:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py tests\unit\test_evaluation_normalization.py tests\unit\test_evaluation_metrics.py tests\unit\test_real_meeting_reference.py tests\unit\test_real_meeting_agreement.py -q
```

Fresh final result: exit 0, `98 passed in 8.17s`.

Fresh remediation quality results: Ruff lint reported `All checks passed!`; Ruff format reported
`6 files already formatted`; `git diff --check` exited 0 with only the repository's existing
LF-to-CRLF working-copy warnings.

## Architect-review remediation — failed slices and strict public contracts

### RED

The behavior changes were isolated and observed failing before production edits.

- A failed frozen meeting represented with `score=None` was rejected by `MeetingEvaluation` before
  slice aggregation: exit 1, `1 failed in 0.19s`.
- The frozen public category names differed from the reviewed contract, and duplicate, reserved,
  path-like, formula-like, control-bearing, spaced, and overlength labels were all accepted: exit
  1, `13 failed in 0.42s`.
- `MeetingScore` accepted integer truth values, top-level lists, nested lists, malformed
  substitution pairs, empty/non-string deletion tokens, and malformed insertion sequences: exit
  1, `13 failed, 10 deselected in 0.31s`.

The new semantic bootstrap fixture passed against the existing production implementation. It is a
coverage remediation rather than a production workaround: a Vietnamese cardinal reference and
digit hypothesis have nonzero normalized errors but zero semantic-normalized errors, so a future
normalized/semantic interval-field swap will fail deterministically.

### GREEN behavior

- `MeetingEvaluation.score` is optional only to represent a failed frozen meeting. Identity,
  duration, and all slice memberships remain mandatory. Overall and category reports count every
  meeting and its duration; each report pools only available scores while passing its exact failed
  meeting count to `aggregate_scores`. Any affected headline is therefore exactly `None`, including
  failed-only slices, and never describes the successful subset. A success-only slice retains zero
  failures and a non-null headline, proving failure propagation is per slice rather than global.
- Public `real-meeting-slices-v1` freezes the exact ordered categories `domain`,
  `capture_condition`, `capture_facets`, `speaker_count_bucket`, `noise_level`, `reverb_level`,
  `overlap_level`, `accent`, `code_switch_level`, `duration_bucket`, and `original_format`.
  Missing, unknown, reserved, or reordered policy categories are rejected.
- Meeting memberships must contain exactly the v1 category set. Labels are exact immutable tuples
  of unique 1–64 character ASCII safe tokens matching
  `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. Reserved `__all__`, control characters, path separators,
  spreadsheet formula prefixes, whitespace, duplicates, and mutable containers are rejected.
  Final report identities are defensively checked for unique `(category, label)` pairs.
- `MeetingScore.empty_hypothesis` must be an exact boolean. Substitutions must be an exact outer
  tuple of exact two-string tuples, deletions an exact tuple of nonempty string tokens, and inserted
  sequences an exact outer tuple of nonempty exact string tuples. Mutable or malformed nested
  values fail during construction, before aggregation or bootstrap can consume them.
- The two 10,000-repetition bootstrap tests now independently reconstruct every metric interval and
  explicitly prove semantic WER/CER intervals differ from normalized WER/CER when their source
  counts differ.
- Alignment token diagnostics remain private-only analysis data. They must not be added to the
  public projection; only allowlisted aggregate counts and safe category outputs may cross the
  public reporting boundary.

Focused result after implementation:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py -q
```

Exact result: exit 0, `53 passed in 0.77s`.

Focused plus Task 6 normalization/metrics and Task 5 reference/agreement regressions:

```powershell
..\..\.venv\Scripts\python.exe -m pytest tests\unit\test_real_meeting_scoring.py tests\unit\test_real_meeting_bootstrap.py tests\unit\test_real_meeting_slices.py tests\unit\test_evaluation_normalization.py tests\unit\test_evaluation_metrics.py tests\unit\test_real_meeting_reference.py tests\unit\test_real_meeting_agreement.py -q
```

Fresh final result: exit 0, `127 passed in 4.38s`.

Fresh architect-remediation quality results: Ruff lint reported `All checks passed!`; Ruff format
reported `6 files already formatted`; `git diff --check` exited 0 with only the repository's
existing LF-to-CRLF working-copy warnings.
