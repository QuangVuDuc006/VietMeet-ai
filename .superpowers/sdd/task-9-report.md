# Task 9 report — privacy-safe reporting

## Scope delivered

- Added immutable `BenchmarkResult` reporting input composed from existing run,
  scoring, slice, performance, and resource aggregate contracts. Per-meeting
  JSON-safe material is explicitly private-only.
- Added separate private and public writers. Private reports use the hardened
  `run_state._atomic_write` capability primitive; public reports are a fixed
  allowlist of aggregate `summary.json`, `slices.csv`, and `report.md`.
- Added a recursive public-artifact validator with stable, payload-free issue
  codes, plus a minimal serialized-input CLI. It reports only public artifact
  names and validation issue count.

## Privacy properties exercised

- Synthetic canaries cover transcript, subject key, absolute private path,
  meeting ID, filename, per-file SHA-256, nested payloads, and CLI input.
  They remain in the private report and are absent from all public bytes and
  CLI output.
- Public projection omits run identities/hashes, excluded meeting IDs,
  per-meeting diagnostics, raw errors, resource traces, and error-analysis
  tokens. It preserves unavailable metrics as `not_available` with a stable
  reason; frozen failures yield `headline_metrics: null`.
- Suppressed slice reports are filtered before CSV serialization. The validator
  rejects malformed JSON/CSV/Markdown, unknown artifacts, nested private field
  structures, symlinks/reparse points, and linked output-root ancestors without
  echoing source data or paths.
- Private root replacement immediately before atomic replacement fails closed;
  this is delegated to the established capability implementation.

## Evidence

- Initial RED: `python -m pytest tests/unit/test_real_meeting_reporting.py -q`
  failed at collection with `ModuleNotFoundError: evaluation.real_meeting.reporting`.
- Final focused: `12 passed` in `tests/unit/test_real_meeting_reporting.py`.
- Related regression command passed: `206 passed` across reporting, privacy,
  schema, run-state, scoring, slices, and performance-metrics unit tests.
- `ruff check` passed for all Task 9 files; `ruff format --check` reported all
  three files already formatted; `git diff --check` passed before staging.

## Limitations and handoff

- This is report projection and leakage validation only. It makes no claim
  about real meeting quality, human labels, dataset representativeness, or live
  benchmark performance.
- The CLI deliberately accepts only the small synthetic serialized aggregate
  interface. Task 10 may compose `BenchmarkResult` from its orchestration
  outputs but should not relax the public allowlist or private capability path.

## Fix round 1 — security gate evidence

- RED/GREEN: added canary-bearing duplicate JSON at nested depth; the original
  parser accepted the final duplicate key, and the hardened parser now returns
  only `invalid_json`. JSON is parsed with a duplicate-key hook at every depth.
- RED/GREEN: added duplicate/reordered CSV headers and formula-leading cells.
  CSV validation now checks the complete ordered unique header before reading
  rows, catches parsing/conversion/overflow errors as `invalid_csv`, and rejects
  formula-leading cells.
- RED/GREEN: public writing now builds and validates the complete projection
  in memory before creating the output root. Until slice taxonomy is versioned,
  only the aggregate `__overall__/__all__` row is permitted; specific caller
  labels fail without artifacts being written.
- RED/GREEN: the private report now contains full accuracy edits/error
  analysis, slices, performance, resource summary, safe run record, and private
  material. `BenchmarkResult` enforces the frozen-failure/status/null-headline
  relation and bounded resource-unavailability contract.
- RED/GREEN: CLI parse errors use the fixed `report_generation_failed` code and
  do not echo a canary supplied as an unknown argument.
- RED/GREEN: private `run_state._atomic_write` re-resolves and identity-checks
  source, target, root, and parent after backup and immediately before replace.
  A deterministic root-swap regression now fails before replacement.
- RED/GREEN: public writes capture root/temp identities, revalidate immediately
  before replace, verify final disk identity/content, and derive artifact
  hashes/sizes from verified bytes. Nested directories and links are recursively
  inspected by the validator.

### Fix round verification

- Focused reporting and run-state tests: `72 passed`.
- Related reporting/privacy/schema/run-state/scoring/slices/performance suite:
  `218 passed`.
- Ruff check passed; `ruff format --check` reported five files formatted;
  `git diff --check` passed.

## Fix round 2 — re-review evidence

- RED/GREEN: validator reads now use the existing identity-verified file-handle
  primitive instead of `Path.read_bytes`. A deterministic regular-file to
  symlink swap produces only `artifact_unreadable`; the outside canary is not
  read or returned.
- RED/GREEN: validator wraps traversal and per-path filesystem races. `iterdir`,
  lstat/type, deletion, permission, and reparse failures now return stable safe
  issue codes (`artifact_scan_failed`, `unsafe_artifact`, or
  `artifact_unreadable`) without host path or exception text.
- RED/GREEN: finite-number conversion catches overflow/type/value errors; a
  4000-digit JSON integer returns `invalid_public_schema` rather than escaping.
- RED/GREEN: private benchmark slice reports remain accepted and preserved in
  the private report. Public output suppresses all non-overall rows after
  checking `summary is None`, emits only the overall CSV row when available,
  and includes the fixed structured reason
  `public_slice_taxonomy_not_versioned` in summary and Markdown. No raw slice
  labels are emitted.

### Fix round 2 verification

- Focused reporting and run-state tests: `75 passed`.
- Related reporting/privacy/schema/run-state/scoring/slices/performance suite:
  `221 passed`.
- Ruff check passed; `ruff format --check` reported three files formatted;
  `git diff --check` passed.

## Fix round 3 — public-root anchoring evidence

- RED/GREEN: added a deterministic root-to-symlink swap after initial root
  validation and before traversal. The former validator followed the outside
  tree; the anchored validator returns only `unsafe_public_root` and exposes no
  canary.
- RED/GREEN: repeated the attack by replacing an owned ancestor with a
  directory symlink. The anchor captures lexical absolute root and no-follow
  identities for root plus the existing ancestor chain, and rechecks them
  before/after traversal and before/after every verified artifact read.
- Root identity/link/reparse errors now produce `unsafe_public_root`; traversal
  faults retain the separate `artifact_scan_failed` safe code. Artifact handle
  identity checks remain in place.

### Fix round 3 verification

- Focused reporting and run-state tests: `77 passed`.
- Related reporting/privacy/schema/run-state/scoring/slices/performance suite:
  `223 passed`.
- Ruff check and format check passed; `git diff --check` passed.

## Fix round 4 — pre-read public-root revalidation

- RED: a deterministic regression swaps the public root on the second
  `summary.json` link check, after the validator's per-loop anchor check. The
  original implementation opened and identity-verified the outside file, then
  invoked the custom outside-handle read spy before its post-read anchor check;
  the focused test failed with `outside_read_calls == [True]`.
- GREEN: `_read_verified_public` now requires the captured `_PublicRootAnchor`,
  preserves the opened-handle/path/link identity checks, revalidates the anchor
  immediately before `handle.read()`, and revalidates again after the read. An
  invalid anchor closes the handle without reading. Both validation and public
  writer verification pass their captured root anchor.
- The regression requires the validator to return only `unsafe_public_root`,
  never invoke the outside read spy, and expose neither the outside canary nor
  its path.

### Fix round 4 verification

- Focused new regression: `1 passed` after the expected RED failure.
- Full reporting tests: `29 passed`.
- Related reporting/privacy/schema/run-state/scoring/slices/performance suite:
  `224 passed`.
- Ruff check passed; Ruff format check reported both changed Python files
  already formatted; `git diff --check` passed.

## Fix round 5 — anchored identity capture and open

- RED: added a deterministic swap/capture/open/restore regression. The attack
  swaps the public root after the validator loop's check, captures and opens the
  outside `summary.json`, then restores the original root immediately before
  the round-4 pre-read anchor check. The prior code read the outside canary and
  returned `invalid_json`; the test accepts only `unsafe_public_root` or
  `artifact_unreadable` and requires the outside-handle read spy to remain
  untouched.
- GREEN: expected pathname identity is now captured inside
  `_read_verified_public`. Root-anchor checks sandwich link/reparse and pathname
  identity capture, descriptor open, handle identity comparison, pathname/link
  identity recheck, and the read. The descriptor uses `O_NOFOLLOW` where the
  host exposes it, plus the existing no-follow link/reparse and identity checks;
  every mismatch closes without reading.
- The public writer passes only its required installed identity into the same
  reader, while public validation no longer captures a target identity outside
  the anchored read sequence.

### Fix round 5 verification

- Focused new regression: `1 passed` after the expected RED failure.
- Persistent-swap plus swap/restore regressions: `2 passed`.
- Full reporting tests: `30 passed`.
- Related reporting/privacy/schema/run-state/scoring/slices/performance suite:
  `225 passed`.
- Ruff check and format check passed for both changed Python files;
  `git diff --check` passed.

The only residual claimed is a precise swap-and-restore occurring wholly inside
one individual anchor/identity/open/read syscall sandwich; the surrounding
user-space checks cannot observe a change contained entirely within one such
operation boundary.
