# VietMeet AI

VietMeet AI is a Vietnamese meeting transcription and intelligence platform. The current baseline
contains a FastAPI service, secure private audio upload, canonical audio preprocessing, local
Vietnamese transcription with faster-whisper, timestamped transcript persistence, a reproducible
offline STT evaluation runner, PostgreSQL, SQLAlchemy, Alembic, and test/lint tooling.

The synchronous MVP pipeline is:

```text
upload
-> validation
-> mono 16 kHz PCM WAV preprocessing
-> Vietnamese Whisper transcription
-> timestamped transcript persistence
```

## Vietnamese STT Benchmark

A reproducible 100-sample subset of the VIVOS test split (seed 42) was evaluated with
faster-whisper `small` on CUDA/`float16`, using language `vi`, beam size 5, and a 0.6-second
timestamp tolerance.

| Scoring mode | WER | CER |
| --- | ---: | ---: |
| Strict | 28.16% | 12.54% |
| Normalized | 21.75% | 10.67% |
| Semantic-normalized | 21.13% | 10.01% |

The run achieved a 0.0870 real-time factor across 379.380 seconds of audio, with 32.994 seconds of
inference and 0 failed samples. See the [detailed benchmark](docs/benchmarks/stt_vivos_baseline.md).

## Prerequisites

- Python 3.11
- PostgreSQL 16
- FFmpeg and `ffprobe`
- Docker and Docker Compose for the containerized setup

Confirm the local media tools are available with `ffmpeg -version` and `ffprobe -version`. The
Docker image installs both. Missing tools produce client-safe errors; subprocess output and private
paths are not returned by the API.

## Local setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
docker compose up -d db
alembic upgrade head
uvicorn apps.api.main:app --reload
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy the environment file with
`cp .env.example .env`. `DATABASE_URL` is the single source of truth for the API and Alembic and
must use the psycopg 3 SQLAlchemy driver.

The API is at <http://localhost:8000>, health is at <http://localhost:8000/health>, and interactive
documentation is at <http://localhost:8000/docs>.

## Upload and transcript API

```powershell
curl.exe -X POST http://localhost:8000/api/v1/meetings `
  -F "file=@meeting.wav" `
  -F "title=Weekly sync"
```

The required `file` field accepts WAV, MP3, or M4A up to 100 MiB. The optional title is limited to
255 characters. The service does not trust MIME types or client filenames: it streams to private
storage under a UUID key, enforces the limit while writing, verifies the media with `ffprobe`, and
uses FFmpeg to produce mono, 16,000 Hz, signed 16-bit little-endian PCM with video and metadata
removed. Only that server-created canonical WAV is eligible for transcription.

A successful upload returns HTTP 201 after synchronous transcription:

```json
{
  "meeting_id": "<uuid>",
  "job_id": "<uuid>",
  "status": "running",
  "stage": "transcript_completed",
  "progress": 70,
  "transcript_segment_count": 12,
  "audio": {
    "duration_seconds": 123.45,
    "sample_rate": 16000,
    "channels": 1,
    "codec": "pcm_s16le"
  }
}
```

Fetch the ordered transcript with:

```powershell
curl.exe http://localhost:8000/api/v1/meetings/<meeting-uuid>/transcript
```

`GET /api/v1/meetings/{meeting_id}/transcript` returns 404 for an unknown meeting and 409 with
`transcript_not_ready` until a complete transcript is committed. It returns the detected language,
configured model name, and ordered segment timestamps/text. Storage keys, raw model metadata, and
internal errors are never exposed.

## Speech-to-text configuration

The Whisper model is not loaded at import, startup, or health-check time. The first transcription
lazily initializes one process-local model and may download weights; later requests reuse it. The
trusted settings are:

- `WHISPER_MODEL_SIZE` (`tiny`, `base`, `small`, `medium`, `large-v3`, or another compatible model)
- `WHISPER_DEVICE` (`auto`, `cpu`, or `cuda`)
- `WHISPER_COMPUTE_TYPE` (`auto`, `float16`, `int8`, `int8_float16`, or `float32`)
- `WHISPER_LANGUAGE` (defaults to `vi`)
- `WHISPER_BEAM_SIZE` (defaults to 5)
- `WHISPER_MODEL_CACHE_DIR` (optional persistent cache location)
- `WHISPER_TIMEOUT_SECONDS` (defaults to 1800)

The documented local and Compose defaults are `base`, CPU, and `int8`. The stable GPU override
uses `base`, CUDA, and `float16` on the target RTX 3050 with 6 GB VRAM.
GPU support requires a compatible NVIDIA driver and NVIDIA Container Toolkit. It remains optional;
startup, health, migrations, tests, and the default Compose command do not require it.

The model runs with Vietnamese language selection, segment timestamps, beam search, VAD disabled,
and word timestamps disabled. Empty text is skipped; all other output is validated for finite,
monotonic, duration-bounded timestamps before persistence. Confidence remains null because the
baseline does not invent a calibrated value from Whisper diagnostics.

## Docker Compose, GPU mode, and model cache

CPU mode uses the compact `python:3.11-slim` image and requires no NVIDIA runtime:

```powershell
docker compose up --build
docker compose run --rm api alembic upgrade head
```

GPU mode uses the separate `Dockerfile.gpu`, grants the API service all configured GPUs with modern
Compose `gpus: all` syntax, and includes CUDA 12.3, cuBLAS for CUDA 12, and cuDNN 9:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.gpu.yml \
  up --build --force-recreate
```

Before starting the application, verify that Docker can expose the host GPU through the same pinned
CUDA runtime image:

```bash
docker run --rm --gpus all nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04 nvidia-smi
```

After GPU Compose starts, verify CTranslate2 from inside the API container:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.gpu.yml \
  exec api python -c "import ctranslate2; print('CUDA devices:', ctranslate2.get_cuda_device_count())"
```

Expected output on the target machine is `CUDA devices: 1`. If it remains zero, confirm Docker
Desktop GPU support, WSL 2 integration, the NVIDIA driver, and NVIDIA Container Toolkit before
troubleshooting the application.

Validate the effective configurations without starting services:

```bash
docker compose config
docker compose \
  -f docker-compose.yml \
  -f docker-compose.gpu.yml \
  config
```

Both modes mount the named
`whisper_model_cache` volume at `/app/model-cache`, so the slower first-use download survives
container restarts. Model weights are not downloaded during image build and model artifacts are
ignored by Git. Uploaded originals and processed WAVs remain private under the storage mount.

## Offline STT evaluation

Task 6 adds a persistence-free evaluator under `evaluation/`. It calls the same lazy
`SpeechToTextService` model adapter as production, but reads raw model segments so timestamp
integrity can be reported without clamping or repair. It does not create meetings, jobs, or
transcript rows. VAD and word timestamps remain disabled.

Dataset annotation and setup instructions are in
`evaluation/datasets/stt_baseline/README.md`. No real audio or reference transcript is bundled.
After creating and validating the held-out dataset, run the stable GPU configuration with:

```powershell
python scripts/evaluate_stt.py `
  --manifest evaluation/datasets/stt_baseline/manifest.jsonl `
  --model-size base `
  --device cuda `
  --compute-type float16 `
  --language vi `
  --beam-size 5 `
  --dataset-version <immutable-version> `
  --output-dir artifacts/evaluation
```

Every run writes an isolated directory containing configuration and environment metadata,
corpus/category metrics, per-sample JSONL, a Markdown report, worst-CER samples, timestamp failures,
and inference failures. Strict scoring uses NFC, lowercase, and collapsed whitespace. Normalized
scoring additionally replaces Unicode punctuation with word separators. Corpus WER and CER come
from corpus edit counts, not averages of sample percentages.

The same command can measure `small/cuda/float16` by changing only `--model-size`. Known timestamp
problems are reported as structured evaluation output; the runner makes no claim that one model is
best.

## Database and job behavior

Revision `0001_initial_database` creates meetings, jobs, and transcript segments. Revision
`0002_audio_preprocessing` adds the canonical audio key and verified metadata. Revision
`0003_vietnamese_speech_to_text` adds language probability, model and completion metadata and
tightens transcript constraints to non-empty text and strictly positive segment durations.
Segments have a meeting foreign key with deletion cascade, a meeting index, and a unique
`(meeting_id, sequence_number)` constraint.

Jobs transition as follows without marking the broader intelligence pipeline complete:

```text
running / audio_preprocessed / 30
-> running / speech_to_text / 40
-> running / transcript_completed / 70
```

Inference and validation happen outside a database transaction. A rerun then replaces all segments
and updates metadata/job state in one transaction. Failed inference leaves an existing transcript
untouched; failed persistence rolls back the replacement. Original and processed audio are
preserved on transcription failure.

## Quality checks

```powershell
ruff check .
ruff format --check .
pytest
git diff --check
```

Tests use in-memory SQLite, temporary storage, generated media fixtures, and injected fake Whisper
outputs. Default tests never instantiate or download a real model. Real FFmpeg tests skip when the
local tools are unavailable. PostgreSQL migrations and a real upload should also be exercised via
Compose before release.

## Current limitations

This baseline does not include speaker diarization, VAD, summary generation, action items,
background processing, live transcription, Redis, Celery, fine-tuning, authentication, production
deployment, or a frontend.
