# Task 9 — Real Meeting Audio Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a reproducible, privacy-preserving real-meeting evaluation adapter with synthetic verification while keeping all real meeting data outside Git.

**Architecture:** A strict `evaluation.real_meeting` package owns relational manifests, canonical hashing, annotation import, scoring, diagnostics, run lifecycle, resource measurement, and public/private reporting. It reuses stable Task 6/7 primitives and calls the production `SpeechToTextService.transcribe()` path, but does not reuse the flat runner's manifest or partial-success headline aggregation.

**Tech Stack:** Python 3.11, Pydantic 2, PyYAML, jiwer, psutil, optional NVML, pytest 9, Ruff

## Global Constraints

- Work only in `.worktrees/task9-real-meeting-benchmark` on branch `task9-real-meeting-benchmark` based at `32748fbaa5b2d7ec851c3ff9414b0b2e137cba4c`.
- Never stash, reset, overwrite, copy, or commit the primary checkout's pre-existing dirty files.
- Real audio, EAF, segments, predictions, subject mappings, consent records, per-meeting reports, raw errors, checksums, and resource traces stay outside Git.
- Use only synthetic fixtures in tests and examples.
- Keep the flat evaluator, VIVOS behavior, database schema, API, and production transcription behavior compatible.
- Any production STT change must be additive diagnostics only and requires transcript/timestamp/outcome regression tests.
- Frozen-test meeting failure means `completed_with_failures` and `headline_metrics=null`.
- Run focused RED and GREEN commands for every task, then run the related suite.
- Implementation agent, spec reviewer, and code-quality reviewer must be different agents for each task.

## Isolation and rollback strategy

All Task 9 commits remain on the isolated branch. Each task ends in a focused commit so it can be reverted independently with `git revert <commit>`. No task rewrites history. The private-root validator rejects paths inside the repository before reading data. If production diagnostics become necessary, implement them in a separate final commit after adapter tests pass, so the commit can be omitted during integration with user-owned STT edits.

## Privacy boundaries

- Private input root: explicit absolute path outside repository, no symlinks/reparse escapes.
- Private output root: outside repository; contains references, predictions, checkpoints, raw errors, and resource traces.
- Public output: allowlisted aggregate fields only; no transcript, speaker/subject ID, original filename, absolute path, per-file hash, or per-meeting row.
- Validation errors and logs expose structured codes and stable record IDs only.

## File structure

- `evaluation/real_meeting/schema.py`: strict records and enums.
- `evaluation/real_meeting/hashing.py`: canonicalization and identities.
- `evaluation/real_meeting/manifest.py`: bundle loading and cross-record validation.
- `evaluation/real_meeting/elan.py`: secure EAF import.
- `evaluation/real_meeting/agreement.py`: independent-annotation comparison.
- `evaluation/real_meeting/reference.py`: scorable reference assembly.
- `evaluation/real_meeting/scoring.py`: accuracy and error decomposition.
- `evaluation/real_meeting/bootstrap.py`: meeting-cluster confidence intervals.
- `evaluation/real_meeting/slices.py`: category aggregation and suppression.
- `evaluation/real_meeting/vad_metrics.py`: duration-mask metrics.
- `evaluation/real_meeting/timestamp_metrics.py`: integrity and aligned-boundary metrics.
- `evaluation/real_meeting/seam_metrics.py`: ownership-window diagnostics.
- `evaluation/real_meeting/performance_metrics.py`: clocks, RTF, percentiles, resources.
- `evaluation/real_meeting/subprocess_runner.py`: fresh-process repetition protocol.
- `evaluation/real_meeting/run_state.py`: lifecycle, checkpoints, artifacts, completion marker.
- `evaluation/real_meeting/privacy.py`: confinement, redaction, public allowlist.
- `evaluation/real_meeting/reporting.py`: private and public outputs.

---

### Task 0: Commit the reviewed design and implementation plan

**Owner:** primary agent; reviewer: `architect-reviewer` completed read-only review.

**Files:**
- Create: `docs/superpowers/specs/2026-07-22-task-09-real-meeting-benchmark-design.md`
- Create: `docs/superpowers/plans/2026-07-22-task-09-real-meeting-benchmark.md`

- [ ] Run `rg -n "T[B]D|T[O]DO|implement[ ]later|fill[ ]in|similar[ ]to"` against both documents; expect no matches.
- [ ] Run `git diff --check`; expect exit 0.
- [ ] Commit with `git commit -m "docs: design real meeting benchmark"` before production edits.

### Task 1: Package, strict schema, and generated JSON Schema

**Owner:** `eval-engineer`; reviewers: `qa-expert`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/__init__.py`
- Create: `evaluation/real_meeting/schema.py`
- Create: `evaluation/configs/real_meeting_v1.yaml`
- Create: `evaluation/configs/real_meeting_v1.schema.json`
- Modify: `pyproject.toml`
- Test: `tests/unit/test_real_meeting_schema.py`

**Interfaces:**
- Produces: `DatasetRecord`, `MeetingRecord`, `ExcerptRecord`, `SpeakerRecord`, `SegmentRecord`, `BenchmarkConfig`, `RunRecord`.
- Produces: `write_config_schema(path: Path) -> None`.
- All models use `ConfigDict(extra="forbid", strict=True)` and finite numeric constraints.

- [ ] Write tests constructing one valid model of each type and rejecting unknown fields, invalid enums, non-20-minute excerpts, participant cardinality mismatch, invalid timestamp order, non-finite values, and a frozen dataset without hashes.
- [ ] Run `..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_real_meeting_schema.py -q`; expect collection failure because `evaluation.real_meeting.schema` does not exist.
- [ ] Add direct `pydantic`, `PyYAML`, and `psutil` dependencies plus `benchmark-gpu = ["nvidia-ml-py>=12.0,<14.0"]` under `[project.optional-dependencies]`; implement strict models and schema generation. Use integer milliseconds and bytes at persisted boundaries.
- [ ] Generate `evaluation/configs/real_meeting_v1.schema.json` from `BenchmarkConfig.model_json_schema()` using sorted, indented JSON and a trailing newline.
- [ ] Rerun the focused test; expect all schema tests to pass.
- [ ] Run `..\..\.venv\Scripts\ruff.exe check evaluation/real_meeting tests/unit/test_real_meeting_schema.py`; expect exit 0.
- [ ] Commit with `git commit -m "feat(evaluation): add real meeting schemas"`.

### Task 2: Canonical hashing and identity contract

**Owner:** `ai-observability-engineer`; reviewers: `security-auditor`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/hashing.py`
- Test: `tests/unit/test_real_meeting_hashing.py`

**Interfaces:**
- Produces: `canonical_json_bytes(value: object) -> bytes`.
- Produces: `sha256_bytes(data: bytes) -> str` returning `sha256:<64 lowercase hex>`.
- Produces: `hash_file_inventory(root: Path, relative_paths: Iterable[PurePosixPath]) -> str`.
- Produces: `DatasetClosure(relative_paths: tuple[PurePosixPath, ...], canonical_records: tuple[object, ...])`.
- Produces: `build_dataset_hash(descriptor: DatasetRecord, closure: DatasetClosure, root: Path) -> str`, excluding embedded dataset/test hash fields.
- Produces: `build_test_hash(descriptor: DatasetRecord, closure: DatasetClosure, root: Path) -> str` over a caller-validated frozen-test transitive closure.
- Produces: `build_config_hash(config: BenchmarkConfig) -> str` over fully resolved model data.
- Produces: `build_model_hash(model: ModelIdentity, files: Sequence[Path]) -> str` requiring immutable revision or exact inventory.
- Produces: `build_experiment_id(dataset_hash: str, test_hash: str, config_hash: str, model_hash: str, git_commit: str, schema_version: str) -> str`.
- Produces: `build_run_id(now: datetime, nonce: str) -> str`.

- [ ] Write tests for Unicode NFC equivalence, key-order independence, deterministic list order, NaN/Infinity rejection, POSIX path ordering, embedded-hash exclusion, frozen-test transitive membership, resolved-default config changes, immutable model revision/file mutation, experiment stability, and distinct attempt IDs.
- [ ] Run `..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_real_meeting_hashing.py -q`; expect import failure.
- [ ] Implement canonical JSON with `allow_nan=False`, NFC-recursive strings, sorted keys, compact separators, and UTF-8 output. Reject duplicate inventory paths and paths outside the supplied root.
- [ ] Rerun the focused test; expect all hashing tests to pass.
- [ ] Commit with `git commit -m "feat(evaluation): add canonical benchmark hashing"`.

### Task 3: Private-root confinement and relational manifest validation

**Owner:** `eval-engineer`; reviewers: `security-auditor`, then `qa-expert`.

**Files:**
- Create: `evaluation/real_meeting/privacy.py`
- Create: `evaluation/real_meeting/manifest.py`
- Modify: `.gitignore`
- Test: `tests/unit/test_real_meeting_manifest.py`
- Test: `tests/unit/test_real_meeting_privacy.py`

**Interfaces:**
- Produces: `ValidationIssue(code: str, record_id: str | None, message: str)` without private paths/text.
- Produces: `ValidatedPrivateLocation(root: Path, repository_root: Path)` with `resolve_input()` and `resolve_output()` confinement methods.
- Produces: `validate_private_root(private_root: Path, repository_root: Path) -> ValidatedPrivateLocation`.
- Produces: `ConsentRegistry.load(location: ValidatedPrivateLocation, relative_path: PurePosixPath) -> ConsentRegistry`.
- Produces: `ConsentRegistry.verify(reference: str, purpose: str, at: datetime) -> ConsentDecision`.
- Produces: `load_bundle(location: ValidatedPrivateLocation) -> RealMeetingBundle`.
- Produces: `validate_bundle(bundle: RealMeetingBundle, consent_registry: ConsentRegistry, *, verify_files: bool = True) -> tuple[ValidationIssue, ...]`.

- [ ] Write failing tests for repository ancestry in both directions, traversal, absolute/UNC manifest paths, symlink/reparse escape, parent replacement before write, missing files, duplicate IDs, foreign keys, participant count, meeting and subject leakage, normalization mismatch, checksum mismatch, quota failures, safe issue messages, and missing/expired/scope-mismatched/withdrawn consent including withdrawal after dataset freeze.
- [ ] Run both focused test files; expect imports to fail.
- [ ] Implement capability-based confinement before I/O and immediately before atomic replacement, versioned consent loading, fail-closed purpose checks before hashing, strict JSONL decoding, referential joins, cross-record validation, Task 6 normalization regeneration, exact-byte checksums, dataset/test closure hashing, hard quota checks, and target-deviation warnings.
- [ ] Add ignore rules for `evaluation/datasets/real_meeting_v1/private/`, real manifests, annotations, checksums, predictions, checkpoints, resource traces, and private reports while preserving `*.example.jsonl`.
- [ ] Rerun focused tests; expect pass.
- [ ] Run existing `tests/unit/test_evaluation_manifest.py`; expect pass unchanged.
- [ ] Commit with `git commit -m "feat(evaluation): validate private meeting bundles"`.

### Task 4: Run-state journal, checkpoints, and artifact finalization

**Owner:** `ai-observability-engineer`; reviewers: `qa-expert`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/run_state.py`
- Test: `tests/unit/test_real_meeting_run_state.py`

**Interfaces:**
- Produces: `RunJournal.create(location: ValidatedPrivateLocation, run_path: PurePosixPath, record: RunRecord) -> RunJournal`.
- Produces: `RunJournal.checkpoint(meeting_id: str, payload: Mapping[str, object]) -> None`.
- Produces: `RunJournal.transition(state: RunState, *, failures: Sequence[RunFailure]) -> None`.
- Produces: `RunJournal.finalize(artifacts: Sequence[ArtifactRecord]) -> None`.

- [ ] Write tests proving the initial record precedes checkpoints, writes are atomic, duplicate checkpoints are rejected, invalid transitions fail, interrupted runs lack `_COMPLETE`, artifact corruption is detected, and only `completed`/`completed_with_failures` finalization writes an artifact manifest.
- [ ] Run the focused test; expect import failure.
- [ ] Implement immutable transition rules, capability-confined atomic temporary-file replacement with parent revalidation, per-meeting checkpoints, artifact SHA-256 inventory, and `_COMPLETE` creation as the final filesystem operation.
- [ ] Rerun the focused test; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): add durable benchmark run state"`.

### Task 5: Safe ELAN import and reference assembly

**Owner:** `ai-engineer`; reviewers: `security-auditor`, then `eval-engineer`.

**Files:**
- Create: `evaluation/real_meeting/elan.py`
- Create: `evaluation/real_meeting/reference.py`
- Create: `scripts/import_elan_annotations.py`
- Test: `tests/unit/test_real_meeting_elan.py`
- Test: `tests/unit/test_real_meeting_reference.py`

**Interfaces:**
- Produces: `import_eaf(location: ValidatedPrivateLocation, eaf_path: PurePosixPath, excerpt: ExcerptRecord, speakers: Sequence[SpeakerRecord]) -> tuple[SegmentRecord, ...]`.
- Produces: `assign_overlap_roles(segments: Sequence[SegmentRecord]) -> tuple[SegmentRecord, ...]`.
- Produces: `assemble_meeting_reference(segments: Sequence[SegmentRecord]) -> ScorableReference`.

- [ ] Write synthetic EAF tests for valid speaker tiers, missing time slots, DTD/entity declarations, remote/file media URIs, absolute paths, unknown tiers, same-speaker overlaps, Unicode, deterministic IDs, overlap ranking, `[UNK]` exclusion, non-speech exclusion, and normalization regeneration.
- [ ] Run both focused test files; expect imports to fail.
- [ ] Implement an XML pre-scan rejecting `DOCTYPE` and `ENTITY`, parse with stdlib `ElementTree`, never dereference media descriptors, validate tier/time-slot relationships, and emit deterministic segment ordering.
- [ ] Implement overlap ranking by `(start_ms, -duration_ms, speaker_id)` and stream-level normalization after scorable segments are concatenated.
- [ ] Implement CLI arguments `--private-root`, `--repository-root`, `--meeting-id`, `--excerpt-id`, `--eaf`, and `--output`; both input and output must resolve through `ValidatedPrivateLocation`.
- [ ] Rerun focused tests; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): import safe ELAN references"`.

### Task 5A: Synthetic annotation-agreement tooling

**Owner:** `qa-expert`; reviewers: `eval-engineer`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/agreement.py`
- Test: `tests/unit/test_real_meeting_agreement.py`

**Interfaces:**
- Produces: `compare_annotations(left: Sequence[SegmentRecord], right: Sequence[SegmentRecord], frame_ms: int = 10) -> AnnotationAgreement`.
- Reports bidirectional normalized WER/CER, symmetric means, start/end boundary median and p95, tag precision/recall/F1, overlap-mask precision/recall/F1/IoU, matching coverage, and review-trigger flags.

- [ ] Write tests for identical annotations, insert/delete disagreement, unmatched boundaries, tag disagreement, overlap masks, zero denominators, symmetric text metrics, and exact 5%/250 ms/750 ms trigger boundaries.
- [ ] Run the focused test; expect import failure.
- [ ] Implement deterministic monotonic segment matching and frame-mask comparison without depending on real annotations.
- [ ] Rerun the focused test; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): compare meeting annotations"`.

### Task 6: Accuracy scoring, bootstrap, slices, and entity diagnostics

**Owner:** `eval-engineer`; reviewers: `qa-expert`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/scoring.py`
- Create: `evaluation/real_meeting/bootstrap.py`
- Create: `evaluation/real_meeting/slices.py`
- Test: `tests/unit/test_real_meeting_scoring.py`
- Test: `tests/unit/test_real_meeting_bootstrap.py`
- Test: `tests/unit/test_real_meeting_slices.py`

**Interfaces:**
- Produces: `score_meeting(reference: ScorableReference, hypothesis: str) -> MeetingScore`.
- Produces: `aggregate_scores(scores: Sequence[MeetingScore], *, frozen_failures: int) -> AccuracySummary`.
- Produces: `cluster_bootstrap(scores: Sequence[MeetingScore], repetitions: int, seed: int) -> ConfidenceInterval`.
- Produces: `build_slice_reports(meetings: Sequence[MeetingEvaluation], policy: SlicePolicy) -> tuple[SliceReport, ...]`.

- [ ] Write tests for exact S/D/I/H counts, corpus micro versus mean, meeting macro/median/worst, 10,000-repetition fixed-seed determinism, frozen failure nullification, empty transcript deletions, top errors, repeated hallucinations, entity token/span metrics, unavailable P/R/F1, multi-label slices, and `<30m`/`<3 meetings` suppression.
- [ ] Run the three focused test files; expect import failures.
- [ ] Implement scoring using Task 6 normalization and jiwer alignment primitives, preserving canonical metric names. Implement bootstrap by resampling meeting clusters and recomputing pooled counts per replicate.
- [ ] Implement slice membership without treating overlapping slices as additive totals.
- [ ] Rerun focused tests; expect pass.
- [ ] Run existing normalization and metric tests; expect pass unchanged.
- [ ] Commit with `git commit -m "feat(evaluation): score real meeting accuracy"`.

### Task 7: VAD, timestamp, and ownership-seam metrics

**Owner:** `ai-engineer`; reviewers: `qa-expert`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/real_meeting/vad_metrics.py`
- Create: `evaluation/real_meeting/timestamp_metrics.py`
- Create: `evaluation/real_meeting/seam_metrics.py`
- Test: `tests/unit/test_real_meeting_vad_metrics.py`
- Test: `tests/unit/test_real_meeting_timestamp_metrics.py`
- Test: `tests/unit/test_real_meeting_seam_metrics.py`

**Interfaces:**
- Produces: `merge_intervals(intervals: Iterable[TimeInterval]) -> tuple[TimeInterval, ...]`.
- Produces: `calculate_vad_metrics(reference, predicted, transcripts, duration_ms, outcome) -> VadMetrics`.
- Produces: `calculate_timestamp_metrics(reference, predictions, duration_ms, alignment) -> TimestampMetrics`.
- Produces: `ownership_seams(windows: Sequence[ChunkWindow]) -> tuple[int, ...]`.
- Produces: `calculate_seam_metrics(reference_tokens, hypothesis_tokens, seams_ms, duration_ms) -> SeamMetrics`.

- [ ] Write tests for interval union, speech miss, silence intrusion, correct/false no-speech, transcript in verified silence, invalid/negative/reversed/out-of-order/out-of-range timestamps, aligned boundary median/p95/coverage, 300/5 ownership boundaries near 297.5/592.5 seconds, ±10-second partitioning, duplicate/omission events, and hourly rates.
- [ ] Run focused tests; expect import failures.
- [ ] Implement pure deterministic interval/alignment functions and reuse Task 7 `ChunkWindow` ownership data rather than hardcoded 300-second seams.
- [ ] Rerun focused tests; expect pass.
- [ ] Run existing timestamp/chunking tests; expect pass unchanged.
- [ ] Commit with `git commit -m "feat(evaluation): add meeting pipeline diagnostics"`.

### Task 8: Performance metrics and resource sampling

**Owner:** `performance-engineer`; reviewers: `ai-observability-engineer`, then `qa-expert`.

**Files:**
- Create: `evaluation/real_meeting/performance_metrics.py`
- Test: `tests/unit/test_real_meeting_performance_metrics.py`

**Interfaces:**
- Produces: `ResourceSampler(pid: int, interval_seconds: float = 0.1)` context manager.
- Produces: `calculate_rtf(wall_seconds: float, audio_seconds: float) -> float`.
- Produces: `summarize_performance(observations: Sequence[PerformanceObservation]) -> PerformanceSummary`.
- Produces: `compare_prediction_hashes(runs: Sequence[PredictionDigest]) -> DeterminismReport`.

- [ ] Write tests with fake clocks/process collectors for zero duration, process-tree peak RSS, unavailable NVML, optional-extra metadata, sampler cleanup, type-7 p50/p90/max, failed-meeting exclusion counts, duration-weighted RTF, three-repetition median, and deterministic prediction hashes.
- [ ] Run the focused test; expect import failure.
- [ ] Implement monotonic-nanosecond timing, injectable collectors, daemon sampling with guaranteed stop/join, optional NVML import, and explicitly named model/STT/job timing fields.
- [ ] Rerun focused tests; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): measure meeting benchmark resources"`.

### Task 8A: Additive production diagnostics snapshot

**Owner:** `ai-engineer`; reviewers: `qa-expert`, then `architect-reviewer`.

**Files:**
- Modify: `services/stt/contracts.py`
- Modify: `services/stt/whisper_service.py`
- Modify: `tests/unit/test_whisper_service.py`
- Modify: `tests/integration/test_stt_long_audio.py`

**Interfaces:**
- Produces: immutable `TranscriptionDiagnostics(primary_vad_intervals, primary_vad_provenance, chunk_windows, model_call_seconds, seam_reconciliation)`; the current backend sets intervals to `None` and provenance to `backend_does_not_expose_primary_vad_intervals`.
- Produces: `SpeechToTextService.last_transcription_diagnostics`, reset at the beginning of every `transcribe()` call and snapshotted before return or failure.

- [ ] Add regression tests running identical mocked model and VAD inputs while inspecting or ignoring diagnostics; assert byte-equivalent serialized transcript text, identical timestamps, outcome, language, probability, and inference seconds. Assert no second VAD call occurs and unavailable primary intervals carry the exact provenance code.
- [ ] Run focused existing service/long-audio tests; expect failure because the diagnostics property does not exist.
- [ ] Implement immutable tuple-based diagnostics without changing decode, merge, VAD, or error decisions; do not recompute primary VAD intervals.
- [ ] Rerun focused and complete STT unit/integration tests; expect pass.
- [ ] Commit separately with `git commit -m "feat(stt): expose immutable benchmark diagnostics"` so integration can omit it if user-owned STT changes supersede the hook.

### Task 9: Privacy-safe reporting

**Owner:** `eval-engineer`; reviewers: `security-auditor`, then `qa-expert`.

**Files:**
- Create: `evaluation/real_meeting/reporting.py`
- Create: `scripts/generate_real_meeting_report.py`
- Test: `tests/unit/test_real_meeting_reporting.py`

**Interfaces:**
- Produces: `write_private_report(result: BenchmarkResult, location: ValidatedPrivateLocation, output_path: PurePosixPath) -> tuple[ArtifactRecord, ...]`.
- Produces: `write_public_report(result: BenchmarkResult, output_root: Path) -> tuple[ArtifactRecord, ...]`.
- Produces: `validate_public_artifacts(output_root: Path) -> tuple[ValidationIssue, ...]`.

- [ ] Write canary tests containing fictional transcript, subject key, private path, meeting ID, filename, and per-file hash; assert none appears in public artifacts while private artifacts retain required fields.
- [ ] Run the focused test; expect import failure.
- [ ] Implement separate writers. Private output must resolve through `ValidatedPrivateLocation` immediately before every atomic replace. Public output may contain only aggregate summary, metrics, category rows, redacted run metadata, and non-identifying plot data. Apply slice suppression before serialization.
- [ ] Rerun focused tests; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): add private and redacted reports"`.

### Task 10: Validation and benchmark orchestration CLIs

**Owner:** `ai-observability-engineer`; reviewers: `security-auditor`, then `architect-reviewer`.

**Files:**
- Create: `scripts/validate_real_meeting_dataset.py`
- Create: `scripts/run_real_meeting_benchmark.py`
- Create: `evaluation/real_meeting/subprocess_runner.py`
- Test: `tests/integration/test_real_meeting_benchmark.py`

**Interfaces:**
- Validator exits `0` only when no error-level issue exists and prints aggregate issue codes without private values.
- Runner resolves YAML, validates consent and hashed inputs, creates the run journal before inference, coordinates three child processes through versioned JSON-lines messages, calls production `transcribe()`, captures immutable diagnostics, checkpoints each meeting, uses repetition zero for accuracy, uses all repetitions for performance/determinism, verifies every required metric is populated or has a structured `not_available` reason, writes private/public reports, and finalizes artifacts.

- [ ] Write integration tests using the deterministic generated bundle and a fake production-compatible transcriber for complete validate → import → benchmark → report, missing/withdrawn consent before inference, failed frozen meeting, crash after one meeting, no-speech, three distinct child PIDs/service constructions, repetition-zero accuracy, all-repetition performance, diagnostic metric inventory, deterministic rerun, public projection, and `_COMPLETE` behavior.
- [ ] Run the integration test; expect script/module import failures.
- [ ] Implement a parent/child subprocess coordinator with schema-validated JSON-lines messages, dependency-injected in-process test transport, deterministic three-repetition ordering, explicit warm-up exclusion, and safe failure transitions. Keep model loading behind the injectable production service factory.
- [ ] Implement validator JSON and human-readable output modes with safe issue codes.
- [ ] Rerun integration tests; expect pass.
- [ ] Commit with `git commit -m "feat(evaluation): orchestrate real meeting benchmark"`.

### Task 11: Repository-safe examples and operator documentation

**Owner:** `qa-expert`; reviewers: `security-auditor`, then `architect-reviewer`.

**Files:**
- Create: `evaluation/datasets/real_meeting_v1/README.md`
- Create: `evaluation/datasets/real_meeting_v1/dataset_card.md`
- Create: `evaluation/datasets/real_meeting_v1/manifests/meetings.example.jsonl`
- Create: `evaluation/datasets/real_meeting_v1/manifests/excerpts.example.jsonl`
- Create: `evaluation/datasets/real_meeting_v1/manifests/speakers.example.jsonl`
- Create: `evaluation/datasets/real_meeting_v1/manifests/segments.example.jsonl`
- Create: `docs/evaluation/real-meeting-annotation-guidelines.md`
- Create: `docs/evaluation/real-meeting-consent-and-privacy.md`
- Create: `scripts/generate_real_meeting_fixture.py`
- Modify: `README.md`
- Test: `tests/regression/test_real_meeting_fixture.py`

**Interfaces:**
- Example manifests contain only fictional `synthetic_rm_*` identities. `generate_real_meeting_fixture.py` creates a complete temporary private bundle with PCM WAV, safe EAF, consent registry, manifests, and exact checksums.
- Documentation defines acquisition gates, 30-minute pilot, 90-minute agreement workflow, 360-minute adjudication, freeze procedure, withdrawal, and public release checklist.

- [ ] Write a regression test generating a bundle under `tmp_path`, asserting every identity begins with `synthetic_`, scanning for private path/PII canaries, importing the EAF, and validating all files/checksums with verification enabled.
- [ ] Run the focused test; expect failure because examples do not exist.
- [ ] Add complete example records, deterministic fixture generation using stdlib `wave`, and documentation explicitly marking human/data milestones not executed.
- [ ] Add Task 9 commands and privacy boundary to README without changing recorded Task 6–8 benchmark results.
- [ ] Rerun the focused test; expect pass.
- [ ] Commit with `git commit -m "docs(evaluation): document real meeting benchmark"`.

### Task 12: Compatibility, privacy, and completion verification

**Owner:** `qa-expert`; reviewers: `security-auditor`, then `architect-reviewer`.

**Files:**
- Modify only files required by failures proven during this task.

- [ ] Run all Task 9 unit tests: `..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_real_meeting_*.py -q`; expect zero failures.
- [ ] Run integration/regression tests: `..\..\.venv\Scripts\python.exe -m pytest tests/integration/test_real_meeting_benchmark.py tests/regression/test_real_meeting_fixture.py -q`; expect zero failures.
- [ ] Run Task 6–8 regression tests: `..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_evaluation_normalization.py tests/unit/test_evaluation_metrics.py tests/unit/test_evaluation_timestamps.py tests/unit/test_stt_chunking.py tests/unit/test_whisper_service.py tests/integration/test_stt_evaluation.py tests/integration/test_stt_long_audio.py -q`; expect zero failures or only the existing host-FFmpeg skips when the full suite is run.
- [ ] Run full Python suite: `..\..\.venv\Scripts\python.exe -m pytest`; expect zero failures.
- [ ] Run `..\..\.venv\Scripts\ruff.exe check .`; expect exit 0.
- [ ] Run `..\..\.venv\Scripts\ruff.exe format --check .`; expect exit 0.
- [ ] Run the repository's configured Python typecheck command if present; if none is configured, record `not_applicable` with inspected `pyproject.toml` evidence rather than inventing a command.
- [ ] Run the frontend build only if Task 9 changes frontend inputs; otherwise record it as not applicable and verify no frontend file changed.
- [ ] Run `git diff --check`; expect exit 0.
- [ ] Search tracked files for private extensions, absolute private paths, raw prediction names, and non-synthetic manifest identities; expect no match outside documentation describing forbidden data.
- [ ] Execute the one-command synthetic validator and fake-transcriber benchmark; expect a completed run, deterministic hashes, no public canary leakage, and `_COMPLETE` only after artifact finalization.
- [ ] Record final branch log, diff stat, and `git status --short`.
- [ ] Commit verified fixes with a focused message if verification required changes.

## Completion gates

- Strict schemas and generated schema artifact agree.
- Synthetic manifest bundle passes all cross-record, normalization, leakage, checksum, and quota fixtures.
- Unsafe roots, paths, symlinks, XML entities, and remote media references fail closed.
- Hashes are deterministic and one-byte mutations change the appropriate identity.
- Frozen meeting failure nulls headline metrics and prevents `completed` state.
- Interrupted runs never contain `_COMPLETE`.
- Public artifacts contain no transcript, participant identifier, private path, filename, or per-file hash canary.
- Task 6–8 regression tests, full pytest, Ruff lint, Ruff format check, and `git diff --check` pass.
- No private meeting data is tracked.
- Human pilot, double annotation, gold duration, and frozen real benchmark remain explicitly incomplete until private evidence exists.
