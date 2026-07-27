# Vietnamese STT baseline dataset

This directory is the versioned home for the held-out Task 6 reference dataset. Audio and real
reference transcripts are intentionally not included. Keep private audio under `audio/`; that
directory is ignored by Git.

## Manifest format

Use UTF-8 JSONL with one object per line. `sample_id`, `audio_path`, `reference_text`, and
`category` are required. All paths must be relative to this directory and must resolve inside it.
The remaining supported fields are optional:

- `duration_seconds`: finite number greater than zero
- `speaker_count`: positive integer
- `accent`: annotation such as the speaker's self-reported or curator-assigned accent region
- `noise_level`: a dataset-defined label such as `clean`, `moderate`, or `heavy`
- `domain`: meeting domain or subject taxonomy
- `contains_technical_terms`: JSON boolean
- `notes`: short annotation notes; do not place secrets or unnecessary personal data here

`manifest.example.jsonl` contains placeholders only. It is not a runnable dataset and must not be
renamed and evaluated until every placeholder is replaced and the referenced audio exists.

## Reference annotation guidelines

1. Transcribe the speech that is audible. Do not use an LLM to generate or repair references.
2. Preserve Vietnamese diacritics and save text as Unicode NFC. The evaluator also applies NFC,
   but annotations should be readable and consistent at the source.
3. Use ordinary Vietnamese spelling for what was spoken. Do not replace a word with a synonym,
   silently correct a speaker's wording, or expand an acronym that was spoken as an acronym.
4. Keep meaningful filled pauses and spoken repetitions if they are intelligible. Marking
   inaudible speech must follow one frozen project convention; do not invent a new marker per
   sample.
5. Apply punctuation and capitalization consistently. Strict scoring retains punctuation after
   lowercasing; normalized scoring replaces every Unicode punctuation character with a word
   separator. Neither mode removes accents or changes vocabulary.
6. Include numbers in one consistent written form across the dataset. Record the selected number
   convention in the dataset version notes before annotation begins.
7. For overlapping speakers, transcribe all intelligible speech in audible order using one
   documented convention. `speaker_count` is metadata only; this task does not diarize speakers.
8. Have a second Vietnamese-speaking reviewer check each reference against the audio. Resolve
   disagreements before freezing a dataset version.
9. Keep categories and optional label vocabularies stable within a version. A label taxonomy
   change requires a new dataset version.
10. Never include participant names or confidential content unless collection, storage, and use
    are authorized for this evaluation.

## Scoring normalization

The evaluator reports three complementary scoring modes. Strict WER/CER retains punctuation after
Unicode NFC normalization, lowercasing, and whitespace cleanup. Existing normalized WER/CER also
replaces punctuation with word separators. Semantic-normalized WER/CER applies that punctuation
handling and additionally converts unambiguous Vietnamese cardinal-number phrases, such as `chín
mươi sáu` and `một trăm linh năm`, to Arabic digits.

Semantic-normalized metrics supplement rather than replace strict and existing normalized metrics.
All three modes remain in per-sample and corpus results so recognition differences unrelated to
number formatting stay visible.

## Creating the real dataset

1. Collect consented, held-out Vietnamese meeting clips that are not training data.
2. Run each source through the existing production FFmpeg preprocessing path so the evaluated
   files are mono 16 kHz PCM WAVs. Do not add evaluator-only filtering, VAD, or chunking.
3. Copy the canonical WAV files into `audio/` using non-sensitive stable filenames.
4. Duplicate `manifest.example.jsonl` as `manifest.jsonl`, then replace the example line with one
   line per real clip. Remove all placeholder values.
5. Create verbatim human references using the rules above, review them, and add metadata using a
   frozen taxonomy.
6. Record durations from the canonical files when available. If omitted, the evaluator uses local
   `ffprobe` before inference.
7. Assign an immutable dataset version (for example, an internal release identifier or content
   hash) and retain the exact manifest for all comparisons.
8. Validate the manifest without loading Whisper:

   ```powershell
   python -c "from pathlib import Path; from evaluation.manifest import load_manifest; print(len(load_manifest(Path('benchmarks/datasets/stt_baseline/manifest.jsonl'))))"
   ```

9. Run the stable baseline from the repository root:

   ```powershell
   python scripts/evaluate_stt.py `
     --manifest benchmarks/datasets/stt_baseline/manifest.jsonl `
     --model-size base `
     --device cuda `
     --compute-type float16 `
     --language vi `
     --beam-size 5 `
     --dataset-version <immutable-version> `
     --output-dir artifacts/evaluation
   ```

To measure `small/cuda/float16` against exactly the same baseline, change only `--model-size` and
use the same manifest, dataset version, beam size, and timestamp tolerances. VAD remains disabled.

## Additive VAD/chunking diagnostics

The command above is the frozen Task 6 legacy invocation: omit both `--vad` and `--chunking` to
preserve its raw evaluation path, artifact field shapes, metrics, and timestamp semantics. For the
separate diagnostic suite, use `benchmarks/datasets/stt_vad/manifest.jsonl` and explicitly opt in
to `--chunking` and, where required, `--vad`. The max-300-second / overlap-5-second settings are
provisional benchmark candidates, not production defaults.

## Benchmark results

See the [detailed VIVOS STT benchmark](../../../docs/benchmarks/stt_vivos_baseline.md) for the
reproducible dataset construction, evaluation configuration, measured results, and limitations.
