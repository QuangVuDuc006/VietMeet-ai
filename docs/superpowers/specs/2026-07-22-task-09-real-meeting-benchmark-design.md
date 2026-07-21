# Task 9 — Real Meeting Audio Benchmark Design

## Goal

Build a versioned, reproducible, privacy-preserving framework for evaluating the production Vietnamese STT pipeline on real meetings without committing real audio, annotations, participant metadata, or raw predictions to Git.

Task 9 delivers framework code, synthetic fixtures, tests, annotation tooling, documentation, and one-command benchmark orchestration. The 30-minute human pilot, 90-minute double annotation, 360-minute adjudicated dataset, and frozen six-hour benchmark remain separate data-collection activities and cannot be marked complete without private evidence.

## Repository and isolation baseline

Development occurs on branch `task9-real-meeting-benchmark` in an isolated worktree created from commit `32748fbaa5b2d7ec851c3ff9414b0b2e137cba4c`.

The primary checkout had six user-owned modified files and two user-owned untracked files before Task 9 began. The isolated branch intentionally excludes those uncommitted changes. In particular, Task 9 does not modify `services/stt/chunking.py`, `services/stt/whisper_service.py`, or their existing tests unless a later, reviewed diagnostic contract proves unavoidable. This avoids overwriting or absorbing unrelated work while preserving an explicit integration risk for final merge.

## Architecture decision

Task 9 is an adapter package under `evaluation/real_meeting/`. It reuses stable Task 6 and Task 7 primitives for normalization, edit counts, timestamp validation, atomic writes, production transcription, and ownership-aware chunk planning. It does not extend the flat evaluation manifest or use the existing evaluator's partial-success aggregation as the benchmark source of truth.

The adapter is divided into focused units:

- `schema.py`: strict Pydantic records, enums, cross-field invariants, and generated JSON Schema.
- `manifest.py`: JSON/JSONL loading, referential integrity, quota validation, split/subject leakage detection, checksum verification, and private-root confinement.
- `hashing.py`: canonical JSON and content-addressed dataset, test, configuration, model, experiment, run, and artifact identities.
- `elan.py`: safe EAF parsing and deterministic conversion into segment records.
- `agreement.py`: deterministic comparison of two independently imported annotation sets.
- `reference.py`: primary-overlap selection, unscorable exclusion, non-speech filtering, and meeting reference assembly.
- `scoring.py`, `bootstrap.py`, and `slices.py`: edit-count aggregation, error decomposition, clustered confidence intervals, entity-sensitive diagnostics, and multidimensional slices.
- `vad_metrics.py`, `timestamp_metrics.py`, and `seam_metrics.py`: pure metric functions accepting explicit reference and prediction data.
- `performance_metrics.py`: clocks, deterministic percentiles, resource sampling, RTF aggregation, and determinism comparison.
- `subprocess_runner.py`: fresh-process repetition protocol and parent/child message validation.
- `run_state.py`: append-safe run lifecycle, meeting checkpoints, artifact manifest, and completion marker.
- `reporting.py` and `privacy.py`: private report generation and allowlisted public projection.

The benchmark runner calls `SpeechToTextService.transcribe()`, not `transcribe_for_evaluation()`, so production VAD, chunking, timestamp restoration, and seam reconciliation remain active.

## Dependency decision

Declare direct dependencies for APIs imported by benchmark code:

- `pydantic>=2.10,<3.0` for strict records and JSON Schema generation;
- `PyYAML>=6.0,<7.0` for checked-in configuration;
- `psutil>=6.0,<8.0` for process-tree resource sampling.

Declare `nvidia-ml-py` under the optional `benchmark-gpu` dependency extra. Missing NVML produces `null` VRAM metrics plus a structured availability reason, never a fabricated zero. Do not add Matplotlib, MeetEval, or jsonschema. Pydantic generates the checked-in JSON Schema; reports remain Markdown/JSON/CSV.

## Private data boundary

The real dataset must use an explicit absolute private root outside the repository:

```text
<PRIVATE_ROOT>/real_meeting_v1/
├── dataset.json
├── manifests/
│   ├── meetings.jsonl
│   ├── excerpts.jsonl
│   ├── speakers.jsonl
│   └── segments.jsonl
├── annotations/*.eaf
├── audio/original/*
├── audio/canonical/*
└── checksums/sha256.txt
```

The CLI resolves both repository root and private root, rejects equality or ancestry in either direction, rejects symlinks/reparse points along sensitive paths, and resolves every referenced file before access. These checks return a `ValidatedPrivateLocation` capability object. Importers, private writers, consent readers, and run journals require this object rather than accepting unconstrained output paths. They revalidate the resolved parent immediately before atomic replacement to reduce symlink-swap exposure. EAF parsing rejects DTDs, entities, remote URLs, `file:` URLs, and media paths outside the private root. Logs and validation issues contain stable IDs and structured codes, never transcript text, participant identity, original filenames, or absolute private paths.

The repository contains only schemas, synthetic examples, synthetic fixtures, documentation, and aggregate redacted reports. `.gitignore` protects conventional private paths, while runtime validation and public-field allowlists provide the primary security boundary.

Consent state is supplied through a separate versioned private registry outside Git. Each record contains an opaque consent reference, form version, allowed purposes, signed time, optional expiry, current state, and optional revocation time. A `ConsentVerifier` is mandatory for validation and benchmark execution. Missing, expired, scope-mismatched, or withdrawn consent fails closed before dataset hashing or inference. Consent state is intentionally not part of the immutable dataset hash so revocation can invalidate a previously frozen dataset without rewriting its history.

## Dataset contract

`dataset.json` contains schema, dataset, annotation-guideline, and normalizer versions; frozen state and time; dataset/test hashes; and privacy classification.

`meetings.jsonl` models source meetings and audio metadata. `excerpts.jsonl` separately models the 18 gold excerpts, their absolute source ranges, split, freeze state, slice labels, and checksum references. `speakers.jsonl` uses meeting-scoped speaker IDs plus a random opaque private `subject_key` for cross-meeting leakage detection. Identity mappings and consent registries remain outside the dataset bundle. `segments.jsonl` is generated from adjudicated EAF and includes timestamps, verbatim/display/derived text, overlap role, uncertainty, scorable state, non-speech event, PII flag, and review state.

Pydantic rejects unknown fields. Bundle validation additionally enforces foreign keys, participant cardinality, 20-minute excerpt duration, same-meeting containment, integer millisecond bounds, unique IDs, same-speaker non-overlap, deterministic overlap groups, derived normalization equality, consent references, split isolation, subject isolation, and dataset quotas.

Hard dataset gates are exactly 360 gold minutes, 120 dev minutes, 240 frozen-test minutes, at least 18 unique subjects, at least 90 double-annotated minutes, no more than five percent unscorable frozen-test duration, at least 60 minutes in every speaker-count bucket, at least 30 high-overlap minutes, and at least 90 code-switch minutes. Domain, accent, and capture quotas are reported targets rather than hard failures.

## Reproducibility and run lifecycle

Canonical JSON is UTF-8, Unicode NFC, key-sorted, compact, finite-number-only, and newline-terminated when written. Hash inventories use POSIX relative paths, exact byte SHA-256 values, and deterministic ordering. Embedded `dataset_hash` and `test_hash` fields are excluded from descriptor hashing, eliminating self-reference; the remaining dataset descriptor, including freeze timestamp and version fields, is included.

- `dataset_hash` covers the hash-field-stripped dataset descriptor plus exact bytes of all immutable manifests, adjudicated EAF files, and canonical audio listed by the closure inventory.
- `test_hash` covers the hash-field-stripped descriptor plus frozen-test excerpts and the transitive meeting, speaker, segment, EAF, and canonical-audio records they reference.
- `config_hash` covers the Pydantic-validated, default-resolved configuration serialized as canonical JSON.
- `model_hash` covers provider/model ID plus an immutable resolved revision, or a sorted exact model-file inventory when no immutable revision is available.
- `experiment_id` is content-derived from dataset, test, configuration, model, code commit, and benchmark schema versions.
- `run_id` uniquely identifies one execution attempt.

The runner creates a `running` record before inference, writes an atomic checkpoint after each meeting, and finalizes an artifact manifest before creating `_COMPLETE`. Supported states are `running`, `completed`, `completed_with_failures`, `partial`, `failed`, and `cancelled`. An interrupted run cannot contain `_COMPLETE`. Any frozen-test meeting failure yields `completed_with_failures` and `headline_metrics=null`.

## Reference and scoring policy

ELAN is the human authoring source; generated `segments.jsonl` is the machine-scoring source. Derived normalized fields are regenerated by code and compared during validation.

At each overlapping region, candidates are sorted by `(start_ms, -duration_ms, speaker_id)`. Rank zero is primary for the single-stream headline; secondary speech remains stored for future diarization. `[UNK]` is represented as a separate unscorable interval and never acts as a wildcard. Non-speech tags are structured fields, not scoring tokens.

Headline metrics are `normalized_wer`, `normalized_cer`, `semantic_normalized_wer`, and `semantic_normalized_cer`. Micro scores pool edit counts. Macro, median, and worst scores are calculated after grouping by meeting. Confidence intervals use 10,000 fixed-seed cluster-bootstrap repetitions by meeting. Semantic normalization is described only as punctuation plus the Vietnamese cardinal normalization actually implemented by Task 6.

Error analysis reports hits, substitutions, deletions, insertions, top substitutions, top deleted words, repeated hallucinated sequences, and empty transcripts. Entity token accuracy and span exact match are supported; precision, recall, and F1 remain `not_available` until a versioned hypothesis extractor and private alias lexicon exist.

Slice reports support domain, primary capture, capture facets, speaker-count bucket, noise, reverb, overlap, accent, code-switch, duration, and original format. Public slices with less than 30 minutes or fewer than three meetings are suppressed or marked preliminary.

## Pipeline diagnostics

VAD metrics operate on explicit interval masks. Reference speech is the union across speakers after excluding uncertainty and unscorable intervals. Timestamp boundary errors are calculated only for aligned segment pairs and always include alignment coverage.

Seams come from actual chunk ownership boundaries returned by the chunk planner. A 300-second chunk with five-second overlap produces ownership seams near 297.5, 592.5, and subsequent stride-derived points. Seam windows are ±10 seconds, with WER inside/outside, duplicate and omission events, and hourly rates.

Pure metric modules accept synthetic or captured diagnostics. An explicit integration task adds an immutable per-call `TranscriptionDiagnostics` snapshot containing chunk windows and ownership, model-call timing, seam reconciliation diagnostics, and an optional primary-VAD field with provenance. The current faster-whisper production call does not expose the primary intervals used by its bundled VAD. Task 9 does not run a second Silero pass and mislabel recomputed intervals as production evidence. Until the backend supplies a behavior-preserving direct hook, production VAD duration metrics carry `not_available: backend_does_not_expose_primary_vad_intervals`; synthetic tests still fully verify the metric functions. Regression tests assert that diagnostics inspection leaves text, timestamps, outcome, language, and inference timing unchanged.

## Performance protocol

Record `model_call_seconds`, `stt_wall_seconds`, and `job_e2e_seconds` separately. A parent coordinator launches three child Python processes through a versioned JSON-lines protocol. Each child constructs a new production service, performs one explicit warm-up excluded from scoring, runs concurrency one, and processes its deterministic meeting-order rotation while sampling RAM/VRAM every 100 ms. Accuracy and error analysis use repetition zero only; all three repetitions contribute performance and determinism observations. Report duration-weighted corpus RTF and per-meeting p50, p90, and maximum RTF. Failed meetings are excluded from latency percentiles but counted and identified as exclusions.

The current worker marks abandoned jobs failed; Task 9 names this behavior fail-safe recovery and does not claim retry or resume support. Determinism compares canonical ordered predictions while excluding clocks, resource samples, paths, and creation timestamps.

## Reporting and privacy projection

Private output contains predictions, references, per-meeting rows, raw error analysis, checkpoints, and resource traces. Public output is produced through a strict allowlist and contains only aggregate `summary.md`, `metrics.json`, `per_category.csv`, `run_metadata.redacted.json`, and optional non-identifying plot data. Raw transcript snippets, original paths, subject keys, per-file checksums, and per-meeting rows are forbidden in public output.

## Error handling

Validation uses stable structured codes and collects independent data issues before failing. Security-boundary violations fail immediately. Runner failures preserve the current checkpoint, transition to a non-completed terminal or partial state, and never create `_COMPLETE`. Optional resource collectors fail open only for their own metric, recording `available=false` and a safe reason; they do not invalidate accuracy output.

## Testing strategy

Every implementation unit follows RED, GREEN, REFACTOR. A deterministic fixture generator writes obvious fictional manifests, a short PCM WAV, safe EAF, consent status, and checksums into a temporary private root. Unit tests cover schema, relationships, hashing, consent, confinement, XML safety, annotation agreement, scoring, bootstrap, overlap, VAD, timestamps, seams, resources, run states, subprocess boundaries, and public privacy. Integration tests run validate → import → benchmark → report with file verification enabled, then cover deterministic reruns, frozen-test failure invalidation, and interrupted-run finalization. Task 6–8 evaluation and STT tests run as compatibility regression.

## Completion boundaries

Framework completion requires code, tests, documentation, synthetic integration, privacy verification, and compatibility regression. It does not imply completion of the human pilot, double annotation, gold dataset, or frozen real-data baseline. No real WER/CER or annotation-agreement result may be emitted without private inputs.
