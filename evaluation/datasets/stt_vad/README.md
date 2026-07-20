# STT VAD and chunking diagnostic dataset

This is a diagnostic manifest suite for evaluating the production STT path with opt-in VAD and
chunking. It complements, but does not replace, the frozen Task 6 baseline dataset. Do not place
recordings in Git; use consented canonical mono 16 kHz PCM WAV files under `audio/` locally.

The suite must include three deliberately small diagnostic groups:

- silence clips with an empty `reference_text`, to verify the successful `no_speech` outcome;
- long recordings that exercise chunk boundaries; and
- seam-focused clips with intelligible words spanning an expected overlap boundary.

`manifest.example.jsonl` has illustrative paths only and is not runnable. Replace every path,
placeholder transcript, and duration with real, reviewed data before use. This diagnostic manifest
is not a substitute for the VIVOS100 quality-gate manifest and must not be used by the three-run
comparison decision.

Run the diagnostic candidates from the repository root. The `300`-second maximum chunk and
`5`-second overlap are validated and selected for the current local-MVP RTX 3050 worker. They
remain configurable and are not a universal or general production default:

```powershell
# Chunked, no VAD
python scripts/evaluate_stt.py --manifest evaluation/datasets/stt_vad/manifest.jsonl `
  --model-size base --device cuda --compute-type float16 --language vi --beam-size 5 `
  --dataset-version <immutable-version> --chunking --max-chunk-seconds 300 `
  --chunk-overlap-seconds 5 --output-dir artifacts/evaluation

# Chunked with VAD
python scripts/evaluate_stt.py --manifest evaluation/datasets/stt_vad/manifest.jsonl `
  --model-size base --device cuda --compute-type float16 --language vi --beam-size 5 `
  --dataset-version <immutable-version> --chunking --max-chunk-seconds 300 `
  --chunk-overlap-seconds 5 --vad --output-dir artifacts/evaluation
```

For a silence clip, the chunked no-VAD command is expected to report a safe empty-transcript
failure because no-VAD production transcription does not classify silence. The VAD command is
expected to record the successful `no_speech` outcome with an empty hypothesis. Keep these results
as diagnostics; they do not enter the VIVOS100 accuracy, RTF, or timestamp gates.
