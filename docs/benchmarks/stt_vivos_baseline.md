# Vietnamese STT Benchmark: VIVOS Baseline

## Purpose

This benchmark provides a reproducible measurement of Vietnamese speech-recognition accuracy and
inference speed for VietMeet's faster-whisper integration. It supports model comparison and
regression tracking on a fixed public baseline; it is not a claim about production meeting
transcription quality.

## Dataset construction

The benchmark uses the VIVOS test split, which contains clean read speech. The final manifest is
`backend/benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl`, identified in the report as
dataset version `vivos-100-seed42-v4`.

- 100 samples
- Randomized, reproducible sampling
- Seed 42
- Maximum 6 samples per speaker

The fixed manifest preserves the selected subset for future comparisons. Sampling randomizes both
speaker order and per-speaker sample order with the seeded manifest builder, then stops after 100
samples while enforcing the per-speaker cap.

## Model and evaluation configuration

| Setting | Value |
| --- | --- |
| Engine and model | faster-whisper 1.2.1, `small` |
| Device | CUDA |
| Compute type | `float16` |
| Language | `vi` |
| Beam size | 5 |
| VAD filter | Disabled |
| Word timestamps | Disabled |
| Timestamp duration tolerance | 0.6 seconds |
| Overlap warning threshold | 0.1 seconds |
| Fail on invalid timestamps | Enabled |
| Timestamp modification | Disabled |

Accuracy rates are corpus-level edit rates, not averages of per-sample percentages. Inference
duration and real-time factor use completed inference calls.

## Final 100-sample results

| Metric | Result |
| --- | ---: |
| Strict WER | 28.16% |
| Strict CER | 12.54% |
| Normalized WER | 21.75% |
| Normalized CER | 10.67% |
| Semantic-normalized WER | 21.13% |
| Semantic-normalized CER | 10.01% |
| Real-time factor | 0.0870 |
| Total audio duration | 379.380 seconds |
| Total inference duration | 32.994 seconds |
| Failed samples | 0 |

Failed samples count inference or duration failures. Timestamp integrity is tracked separately;
the report recorded one sample whose segment end exceeded the audio duration tolerance.

## Earlier 19-speaker smoke baseline

An earlier comparison used 19 samples, one from each speaker. It is useful only as a smoke
baseline because the small sample cannot support a robust model conclusion.

| Model | Normalized WER | Normalized CER | RTF |
| --- | ---: | ---: | ---: |
| base | 0.3660 | 0.1774 | 0.0637 |
| small | 0.2268 | 0.1104 | 0.0854 |

These values should not be substituted for the final 100-sample results. The 19-sample comparison
only verifies that the evaluation path runs and provides an initial smoke-level comparison.

## Semantic normalization

Semantic normalization supplements the existing strict and normalized metrics. It handles
equivalent Vietnamese number expressions, including number words and their corresponding Arabic
digits, so formatting differences do not dominate the measurement. It does not replace strict
scoring: strict, normalized, and semantic-normalized results remain visible together.

## Final benchmark command

The final small-model 100-sample benchmark was run from the repository root against the GPU Compose
service with this command:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec api python scripts/evaluate_stt.py `
  --manifest benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl `
  --model-size small `
  --device cuda `
  --compute-type float16 `
  --language vi `
  --beam-size 5 `
  --dataset-version vivos-100-seed42-v4 `
  --output-dir artifacts/evaluation `
  --timestamp-tolerance-seconds 0.6 `
  --fail-on-invalid-timestamps
```

## Limitations

VIVOS is clean read speech and is not representative of real meetings. This dataset does not cover
overlapping speakers, meeting-room noise, long-form audio, spontaneous speech, or broad regional
accent coverage. Consequently, this benchmark is not evidence of production-level meeting
transcription accuracy.
