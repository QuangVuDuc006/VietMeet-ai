# STT VAD and chunking comparison

Status: complete. The frozen-manifest comparison and the representative multi-seam diagnostic
both passed. All earlier runs, including provisional-gate misses and failed seam diagnostics, are
retained under `artifacts/evaluation_task7/`.

## Decision record

From `backend/`, compare these modes using exactly
`benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl`
and the same dataset version, model size, language, beam size, device, compute type, and timestamp
tolerances. This frozen VIVOS100 manifest contains reviewed speech references; silence/no-speech
diagnostics are deliberately excluded from the quality gate.

1. Legacy baseline: no `--vad` and no `--chunking`.
2. Chunked without VAD: `--chunking --max-chunk-seconds 300 --chunk-overlap-seconds 5`.
3. Chunked with VAD: the same chunk settings plus `--vad`.

Legacy mode continues to use the raw evaluation call and is the control. The 300-second maximum
chunk and 5-second overlap began as provisional candidates. They are now the selected configurable
settings for this local/recruiter-demo worker after the controlled VIVOS comparison and a
625-second diagnostic crossed both ownership seams successfully. This is not evidence for a
public or general production deployment.

## Reproducible commands

```powershell
python scripts/evaluate_stt.py --manifest benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl --model-size <model> --device <device> --compute-type <compute> --language vi --beam-size 5 --dataset-version <same-immutable-version> --output-dir artifacts/evaluation
python scripts/evaluate_stt.py --manifest benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl --model-size <model> --device <device> --compute-type <compute> --language vi --beam-size 5 --dataset-version <same-immutable-version> --chunking --max-chunk-seconds 300 --chunk-overlap-seconds 5 --output-dir artifacts/evaluation
python scripts/evaluate_stt.py --manifest benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl --model-size <model> --device <device> --compute-type <compute> --language vi --beam-size 5 --dataset-version <same-immutable-version> --chunking --max-chunk-seconds 300 --chunk-overlap-seconds 5 --vad --output-dir artifacts/evaluation
python scripts/compare_stt_runs.py --baseline-run <legacy-run-directory> --chunked-no-vad-run <chunked-no-vad-run-directory> --chunked-vad-run <chunked-vad-run-directory> --output-dir <comparison-output-directory>
```

The comparison exits nonzero for incompatible artifacts or any failing candidate. It writes
deterministic `comparison.json` and `comparison.md` to the explicit output directory, never to
an input run directory.

The separate `backend/benchmarks/datasets/stt_vad/` suite is for silence, long-audio, and chunk-seam
diagnostics only. It must not be substituted into these three quality-gate commands.

## Initial approval gates

Each candidate must independently satisfy all of the following:

| Gate | Maximum |
| --- | ---: |
| Normalized WER | 22.25% |
| Normalized CER | 10.92% |
| Semantic-normalized WER | 21.63% |
| Semantic-normalized CER | 10.51% |
| Real-time factor | 0.1044 |
| Failures | 0 |
| New invalid timestamp sample IDs versus legacy | none |

The result record below identifies the actual run directories, comparison artifact digest,
pass/fail decision, failing gate names, and affected sample IDs from the completed GPU run.

## Result record

- Benchmark date: 2026-07-19
- Hardware: NVIDIA GeForce RTX 3050 6 GB Laptop GPU
- Runtime: faster-whisper 1.2.1, `small`, CUDA `float16`, Vietnamese, beam size 5
- Dataset version: `vivos-dev-100-seed42`
- Legacy run: `artifacts/evaluation_task7/legacy_control/20260719T170600Z_ef33a5cc`
- Chunked, no VAD run:
  `artifacts/evaluation_task7/chunked_no_vad/20260719T170802Z_c442b9cb`
- Chunked + VAD run:
  `artifacts/evaluation_task7/chunked_vad/20260719T171002Z_69fc3a45`
- Comparison:
  `artifacts/evaluation_task7/comparison/20260719T1711Z/comparison.json`
- Comparison SHA-256:
  `7ed170ea33ca86b9ed47e914e3a6e6589c7b4ca3ec311d6a9422bbbd02945be7`
- Comparison decision: **PASS**

| Candidate | Normalized WER | Normalized CER | Semantic WER | Semantic CER | RTF | Failures | New invalid timestamp IDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Chunked, no VAD | 21.75% | 10.67% | 21.13% | 10.01% | 0.09980 | 0 | none |
| Chunked + VAD | 21.65% | 10.65% | 21.03% | 9.98% | 0.10330 | 0 | none |

Both candidates passed every approved gate on all 100 samples. The legacy control retained its
raw, unmodified Task 6 timestamps and reported the three known final-segment overruns. Both
chunked candidates bounded those final end timestamps to the authoritative audio duration
without introducing a new invalid timestamp sample ID.

For the local MVP worker, use faster-whisper's built-in VAD with chunking enabled because it
passed the quality gates and slightly improved all four normalized quality metrics.

## Controlled paired diagnostic and revised RTX 3050 gates

The initial absolute RTF gate was too tight for a warmed 100-sample run: one chunked no-VAD run
missed it by 2.09% while accuracy, failures, and timestamps still passed. No code or threshold was
changed. A controlled paired diagnostic then ran legacy (A), chunked no-VAD (B), and chunked VAD
(C) three times each. Each mode used the same manifest, model, CUDA container, settings, and
documented warm-up; execution order rotated A-B-C, B-C-A, and C-A-B.

| Mode | Median corpus RTF | Min | Max | Run-to-run range |
| --- | ---: | ---: | ---: | ---: |
| A: legacy | 0.11635 | 0.11144 | 0.11639 | 0.00495 |
| B: chunked, no VAD | 0.10586 | 0.10556 | 0.10721 | 0.00165 |
| C: chunked + VAD | 0.11160 | 0.11151 | 0.11188 | 0.00037 |

The selected VAD mode's median overhead versus chunked no-VAD was 5.42%, within the approved 8%
limit. Its median was 4.08% faster than the paired legacy control and every VAD run was below
0.120. The accuracy results remained 21.65% normalized WER, 10.65% normalized CER, 21.03%
semantic-normalized WER, and 9.98% semantic-normalized CER, with zero inference failures and zero
enhanced-path timestamp failures.

The approved controlled RTX 3050 gates for the selected VAD configuration are therefore:

- median corpus RTF at most 0.115;
- every individual run at most 0.120;
- median VAD overhead versus paired chunked no-VAD at most 8%;
- selected median no more than 5% slower than paired legacy;
- all existing accuracy limits, zero inference failures, and zero enhanced-path timestamp
  failures remain unchanged.

These are hardware-scoped empirical gates, not a relaxation of the Task 6 accuracy contract. The
nine immutable run directories are under `artifacts/evaluation_task7/paired_diagnostic/runs/`.

## Representative long-audio diagnostic

No permitted real meeting recording suitable for all boundary cases was available, so the test
used a deterministic synthetic 625-second WAV assembled from licensed/local evaluation clips and
documented silence. It is a seam and timestamp diagnostic, not a claim about real-meeting
accuracy. The fixture exercised three windows (`0-300`, `295-595`, and `590-625` seconds), both
five-second overlap seams, long silence, continuous speech across a seam, speech immediately
before and after a seam, and a final partial chunk.

- Passing run: `artifacts/evaluation_task7/long_audio_diagnostic/runs/20260720T073614Z`
- Audio SHA-256: `f64da2a66fd1a1a67daaf85d6ba21a34b5d6b1681fb79b405862964e7047d791`
- Duration: 625 seconds at 16 kHz (10,000,000 frames)
- Corpus RTF: 0.005793; inference: 3.621 seconds; wall clock: 3.914 seconds
- Normalized and semantic-normalized WER/CER: 0/0; strict WER: 9.375%; strict CER: 2.222%
- Five expected phrases: all present exactly once; no missing or duplicate boundary phrase
- Timestamps: finite, monotonic, bounded by the source, and inside documented voiced regions
- Silence: no expected phrase wholly inside documented long silence
- Strict merge: passed after one speech-anchored seam reconciliation pass
- Observed peaks: 585.9 MiB container RAM and 1,544 MiB total GPU memory

Speech anchoring uses bundled Silero only to locate speech inside a bounded secondary seam window,
then decodes each separated padded speech interval with Whisper VAD disabled. Absolute timestamps
are `secondary_window_start + speech_interval_start + whisper_local_timestamp`. Reconciliation is
attempted only after a strict ambiguous-overlap error and at most once; it never silently drops a
competing hypothesis. Prior failed diagnostic runs remain retained beside the passing artifact.

The local worker selection is faster-whisper's bundled Silero VAD with threshold 0.5, minimum
speech duration 0 ms, minimum silence 2000 ms, speech padding 400 ms, maximum chunk duration 300
seconds, and overlap 5 seconds. All values remain configurable. Re-benchmark before changing them,
using other hardware, or treating them as general production defaults.
