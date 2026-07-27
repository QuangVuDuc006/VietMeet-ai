# Task 8A report — additive production diagnostics snapshot

## Runtime replay history

The safe Task 8A runtime change is an inseparable, ordered two-commit code series:

1. `1674b434840c3b8c62a65f920c8b92f46b7bc1f2` — introduces the diagnostics snapshot.
2. `6b252a8c6966b6852fa102b2bf94992a85b9bac8` — fixes context isolation and restores legacy seam-diagnostics behavior.

Manual integration must apply both full SHAs in that order. The first commit must never be replayed alone because it contains the concurrency and seam-reset regressions corrected by the second commit. Integration may instead omit the entire ordered pair.

Any later commit that changes only this report, including the commit recording this history clarification, is documentation-only. It is not part of the runtime replay series and does not replace either code commit above.

## Production path changed

- Entrypoint: `SpeechToTextService.transcribe()` resets call-local evidence and publishes `last_transcription_diagnostics` in `finally`, covering both successful returns and escaping exceptions.
- Model orchestration: existing `inference_seconds` values from legacy, primary VAD, primary chunk, and secondary seam model calls are appended without adding clock reads or model calls.
- Chunk orchestration: `chunk_windows` is built from the already-computed `plan_wav_chunks()` result; no second planning pass occurs.
- Output boundary: the existing `TranscriptionResult` is returned unchanged. The new snapshot is additive and frozen, with tuple collection fields.
- Seam evidence: `seam_reconciliation` directly references the existing frozen `SeamReconciliationDiagnostics` success/failure snapshot or is `None` when no seam reconciliation evidence exists.

## TDD evidence

- RED command:
  `python -m pytest tests/unit/test_whisper_service.py::test_transcription_diagnostics_are_additive_immutable_and_output_neutral tests/unit/test_whisper_service.py::test_no_speech_publishes_direct_model_timing_without_primary_vad_recomputation tests/unit/test_whisper_service.py::test_failed_transcription_replaces_success_diagnostics_without_stale_evidence tests/integration/test_stt_long_audio.py::test_chunk_diagnostics_reuse_canonical_plan_and_direct_model_timings tests/integration/test_stt_long_audio.py::test_secondary_decode_anchors_whisper_timestamps_after_leading_silence -q`
- RED result: collection failed with `ImportError: cannot import name 'TranscriptionDiagnostics' from 'services.stt.contracts'`, proving the required contract was absent.
- Focused GREEN result: the same command passed, `5 passed in 0.47s`.
- Fresh direct owned-file suites: `python -m pytest tests/unit/test_whisper_service.py tests/integration/test_stt_long_audio.py -q` passed, `131 passed in 2.80s`.
- Reviewer regression RED: `python -m pytest tests/unit/test_whisper_service.py::test_concurrent_transcriptions_keep_call_local_diagnostics -q` failed with the first concurrent call exposing `model_call_seconds=()` instead of one timing, confirming shared instance accumulators were unsafe.
- Reviewer regression GREEN plus all diagnostics nodes: `7 passed in 0.56s` after moving mutable evidence into a per-call `ContextVar`.
- Fresh complete related STT suites: `python -m pytest tests/unit/test_whisper_service.py tests/unit/test_transcript_persistence.py tests/unit/test_stt_worker_lock.py tests/unit/test_stt_worker.py tests/unit/test_stt_job_queue.py tests/unit/test_stt_chunking.py tests/integration/test_stt_long_audio.py tests/integration/test_stt_evaluation.py -q` passed, `235 passed in 5.84s`.
- Fresh Ruff verification: `python -m ruff check ...` reported `All checks passed!`; `python -m ruff format --check ...` reported `4 files already formatted`; `git diff --check` exited successfully (only Git's line-ending warning was emitted).

## Properties verified

- Identical mocked primary-VAD transcriptions with and without reading diagnostics produce byte-equivalent serialized results, including transcript text/timestamps, outcome, language, probability, and inference seconds.
- Normal transcribed, verified no-speech, pre-model failure, long-audio chunking, and successful seam reconciliation paths publish structured snapshots.
- A failed call replaces prior successful diagnostics with the evidence from the failed call, preventing stale exposure.
- Concurrent and reentrant call evidence is isolated with `ContextVar`; one call cannot clear or append to another call's windows, model timings, or seam snapshot.
- Snapshot mutation raises `FrozenInstanceError`; collection values are tuples.
- Seam diagnostics reuse the existing object and observing the new snapshot does not trigger a second Silero VAD call.

## Limitations and integration boundary

- The current faster-whisper backend does not expose the primary VAD intervals used by `vad_filter=True`. `primary_vad_intervals` is therefore truthfully `None` and `primary_vad_provenance` is exactly `backend_does_not_expose_primary_vad_intervals`; no VAD recomputation is performed.
- Calls that fail before a model call report `model_call_seconds=()`. Calls whose model iterator raises before the existing timing measurement completes likewise cannot report a fabricated duration.
- No seam evidence is represented as `None`; non-chunked/no-plan windows and no completed model calls are represented as empty tuples.
- The ordered runtime pair above touches user-sensitive STT paths only inside the isolated worktree. Integration may omit the entire pair or replay both commits in order rather than overwriting primary-checkout STT edits.

## QA fix round 1

- Observable snapshot isolation RED: while transcription A remained active, transcription B completed in another thread; A then observed B's shared snapshot with `model_call_seconds=(0.25,)` instead of `None`.
- Legacy seam persistence RED: after a real successful seam reconciliation, a direct non-chunk transcription incorrectly cleared `last_seam_reconciliation_diagnostics` to `None`.
- Minimal fix: the published `last_transcription_diagnostics` value is now a per-context `ContextVar`. Every call sets its context value to `None` immediately, publishes its immutable snapshot in `finally`, and leaves that completed snapshot available in the same context. Mutable evidence still uses a token that is reset in `finally`, so nested transcription restores the outer accumulator without leaking timings.
- Legacy compatibility fix: `last_seam_reconciliation_diagnostics` is reset only when entering chunk transcription, matching the pre-Task-8A behavior. Direct calls leave the legacy property intact while their new snapshot truthfully uses `seam_reconciliation=None`.
- Focused GREEN: concurrent, reentrant, normal, no-speech, failure, long-audio, seam success, and seam failure diagnostics nodes passed, `8 passed in 0.38s`.
- Full related STT GREEN: `236 passed in 3.56s`.
- Ruff check passed, Ruff format check reported all four files already formatted, and scoped `git diff --check` passed.
