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
