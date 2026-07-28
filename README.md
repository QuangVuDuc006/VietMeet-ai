# VietMeet AI

VietMeet AI is a local Vietnamese meeting transcription MVP. It contains a FastAPI upload/status
API, a durable PostgreSQL worker queue, FFmpeg preprocessing, faster-whisper VAD and bounded
chunking, timestamped transcript persistence, a React/Vite frontend, a reproducible offline STT
evaluation runner, SQLAlchemy, Alembic, and test/lint tooling.

Vietnamese quick start: [Hướng dẫn chạy dự án](docs/guides/chay-du-an.md).
Repository conventions: [repository layout](docs/architecture/repository-layout.md).

The asynchronous MVP pipeline is:

```text
upload + validation
-> HTTP 202 queued
-> PostgreSQL worker claim
-> mono 16 kHz PCM WAV preprocessing
-> VAD + bounded Vietnamese Whisper transcription
-> absolute timestamp merge
-> timestamped transcript persistence
-> completed / no_speech / failed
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
- Node.js 22 for direct frontend development
- PostgreSQL 16
- FFmpeg and `ffprobe`
- Docker and Docker Compose for the containerized setup

Confirm the local media tools are available with `ffmpeg -version` and `ffprobe -version`. The
Docker image installs both. Missing tools produce client-safe errors; subprocess output and private
paths are not returned by the API.

## Local setup

```powershell
Copy-Item .env.example .env
Set-Location backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
Set-Location ..
docker compose up -d db
Set-Location backend
alembic upgrade head
uvicorn vietmeet.api.main:app --reload
```

In a second terminal, start the single local worker:

```powershell
python scripts/run_stt_worker.py
```

In a third terminal, start the frontend:

```powershell
Set-Location frontend
npm install
npm run dev
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy the environment file with
`cp .env.example .env`. `DATABASE_URL` is the single source of truth for the API and Alembic and
must use the psycopg 3 SQLAlchemy driver.

The frontend is at <http://localhost:5173>. The API is at <http://localhost:8000>, health is at
<http://localhost:8000/health>, and interactive documentation is at
<http://localhost:8000/docs>.

## Upload and transcript API

```powershell
curl.exe -X POST http://localhost:8000/api/v1/meetings `
  -F "file=@meeting.wav" `
  -F "title=Weekly sync"
```

The required `file` field accepts WAV, MP3, or M4A up to 100 MiB. The optional title is limited to
255 characters. The service does not trust MIME types or client filenames: it streams to private
storage under a UUID key, enforces the limit while writing, and verifies the media with `ffprobe`.
It then returns before FFmpeg preprocessing or STT begins.

A successful upload returns HTTP 202:

```json
{
  "meeting_id": "<uuid>",
  "job_id": "<uuid>",
  "status": "pending",
  "stage": "queued",
  "progress": 0
}
```

Poll without overlapping requests:

```powershell
curl.exe -i http://localhost:8000/api/v1/jobs/<job-uuid>
```

Pending/running responses include `Cache-Control: no-store` and `Retry-After: 1`. The body contains
`job_id`, `meeting_id`, `status`, the last truthful `stage`, monotonic `progress`, and either a
client-safe `error` object or null. Completed transcripts and terminal no-speech jobs reach
progress 100. Failed jobs retain the last completed stage/progress and are not retried
automatically.

Fetch the ordered transcript with:

```powershell
curl.exe http://localhost:8000/api/v1/meetings/<meeting-uuid>/transcript
```

`GET /api/v1/meetings/{meeting_id}/transcript` returns 404 for an unknown meeting, 409
`transcript_not_ready` while processing, and 409 `transcript_unavailable` after failure. A terminal
no-speech job returns HTTP 200 with `segments: []`. Successful speech returns the detected
language, configured model name, and ordered absolute segment timestamps/text. Storage keys, raw
model metadata, and internal errors are never exposed.

## Speech-to-text configuration

The API never loads Whisper. The worker lazily initializes one process-local model on its first
claimed job and reuses it. The trusted settings are:

- `WHISPER_MODEL_SIZE` (`tiny`, `base`, `small`, `medium`, `large-v3`, or another compatible model)
- `WHISPER_DEVICE` (`auto`, `cpu`, or `cuda`)
- `WHISPER_COMPUTE_TYPE` (`auto`, `float16`, `int8`, `int8_float16`, or `float32`)
- `WHISPER_LANGUAGE` (defaults to `vi`)
- `WHISPER_BEAM_SIZE` (defaults to 5)
- `WHISPER_MODEL_CACHE_DIR` (optional persistent cache location)
- `WHISPER_TIMEOUT_SECONDS` (defaults to 1800)
- `STT_VAD_ENABLED`, `STT_VAD_THRESHOLD`, `STT_VAD_MIN_SPEECH_DURATION_MS`,
  `STT_VAD_MIN_SILENCE_DURATION_MS`, and `STT_VAD_SPEECH_PAD_MS`
- `STT_CHUNK_ENABLED`, `STT_MAX_CHUNK_SECONDS`, and `STT_CHUNK_OVERLAP_SECONDS`
- `STT_WORKER_POLL_SECONDS`

The documented local and Compose defaults are `small`, CPU, and `int8`. The GPU override uses
`small`, CUDA, and `float16` on the target RTX 3050 with 6 GB VRAM.
GPU support requires a compatible NVIDIA driver and NVIDIA Container Toolkit. It remains optional;
startup, health, migrations, tests, and the default Compose command do not require it.

The local MVP enables faster-whisper's built-in VAD and bounded chunking. The selected worker
values are threshold 0.5, minimum speech 0 ms, minimum silence 2000 ms, speech padding 400 ms,
maximum chunk duration 300 seconds, and overlap 5 seconds. They passed the controlled RTX 3050
VIVOS comparison and a deterministic 625-second multi-seam diagnostic. They remain configurable
and should be re-benchmarked before changing hardware, changing the values, or treating them as
general production defaults. Chunk timestamps are restored to the original audio timeline,
overlap duplicates are removed, and only a bounded final decoder-end padding may be clamped. An
ambiguous seam receives at most one speech-anchored secondary decode before the same strict merge
validation is reapplied. Word timestamps remain disabled. Confidence remains null because the
baseline does not invent a calibrated value from Whisper diagnostics.

## Docker Compose, GPU mode, and model cache

CPU mode uses the compact `python:3.11-slim` image and requires no NVIDIA runtime:

```powershell
docker compose up --build
```

Compose starts PostgreSQL, a one-shot migration service, the API, the single worker, and the nginx
frontend. Open <http://localhost:3000>. All published ports bind only to `127.0.0.1`; the
unauthenticated upload and GPU inference flow is for local/recruiter-demo use only.

GPU mode uses the separate `Dockerfile.gpu`, grants only the worker all configured GPUs with modern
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

After GPU Compose starts, verify CTranslate2 from inside the worker container:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.gpu.yml \
  exec worker python -c "import ctranslate2; print('CUDA devices:', ctranslate2.get_cuda_device_count())"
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

Both worker modes mount the named `whisper_model_cache` volume at `/app/model-cache`, so the slower
first-use download survives container restarts. Model weights are not downloaded during image
build and model artifacts are ignored by Git. Uploaded originals and processed WAVs remain private
under the shared storage mount. The web container proxies `/api` to FastAPI, so production Compose
uses same-origin requests; explicit local Vite origins are the only default CORS exceptions.

## Offline STT evaluation

Task 6 adds a persistence-free evaluator under `backend/src/vietmeet/evaluation/`. It calls the same lazy
`SpeechToTextService` model adapter as production, but reads raw model segments so timestamp
integrity can be reported without clamping or repair. It does not create meetings, jobs, or
transcript rows. VAD and word timestamps remain disabled.

Dataset annotation and setup instructions are in
`backend/benchmarks/datasets/stt_baseline/README.md`. Run the following commands from `backend/`.
No real audio or reference transcript is bundled.
After creating and validating the held-out dataset, run the stable GPU configuration with:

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

Every run writes an isolated directory containing configuration and environment metadata,
corpus/category metrics, per-sample JSONL, a Markdown report, worst-CER samples, timestamp failures,
and inference failures. Strict scoring uses NFC, lowercase, and collapsed whitespace. Normalized
scoring additionally replaces Unicode punctuation with word separators. Corpus WER and CER come
from corpus edit counts, not averages of sample percentages.

Task 6 legacy CLI defaults, metrics, artifacts, and raw timestamp behavior remain unchanged.
Task 7 adds opt-in `--chunking` and `--vad` modes plus the separate
`scripts/compare_stt_runs.py` gate. On the frozen VIVOS100 manifest, both the chunked no-VAD and
chunked VAD candidates passed all quality, controlled RTX 3050 RTF, failure, and timestamp gates.
The selected VAD profile also passed the retained 625-second synthetic multi-seam diagnostic. See the
[VAD/chunking comparison](docs/benchmarks/stt_vad_comparison.md). Known raw legacy timestamp
problems remain structured evaluation output rather than being silently repaired.

## Database and job behavior

Revision `0001_initial_database` creates meetings, jobs, and transcript segments. Revision
`0002_audio_preprocessing` adds the canonical audio key and verified metadata. Revision
`0003_vietnamese_speech_to_text` adds language probability, model and completion metadata and
tightens transcript constraints to non-empty text and strictly positive segment durations.
Revision `0004_async_processing_jobs` adds safe error codes, normalizes legacy job state, and adds
the `(status, created_at)` FIFO claim index.
Segments have a meeting foreign key with deletion cascade, a meeting index, and a unique
`(meeting_id, sequence_number)` constraint.

The PostgreSQL worker claims one pending job in a short `FOR UPDATE SKIP LOCKED` transaction, then
processes it outside the claim transaction:

```text
pending / queued / 0
-> running / audio_preprocessing / 10
-> running / audio_preprocessed / 25
-> running / speech_to_text / 30..90
-> running / transcript_merge / 92
-> running / transcript_persistence / 95
-> completed / transcript_completed | no_speech / 100
```

Inference and validation happen outside a database transaction. Transcript replacement and the
terminal state commit atomically. A failed job preserves its last truthful stage/progress and a
client-safe error code/message. Worker startup marks abandoned running jobs as
`worker_interrupted`; it never silently retries GPU work. Before recovery, the production worker
acquires one PostgreSQL session-level advisory lock for its lifetime. A second worker exits without
changing active job state, keeping the local single-model/single-GPU ownership rule explicit.

## Quality checks

```powershell
Set-Location backend
ruff check .
ruff format --check .
pytest
git diff --check
Set-Location ..\frontend
npm run lint
npm run typecheck
npm test
npm run build
```

Tests use in-memory SQLite, temporary storage, generated media fixtures, and injected fake Whisper
outputs. Default tests never instantiate or download a real model. Real FFmpeg tests skip when the
local tools are unavailable. PostgreSQL migrations and a real upload should also be exercised via
Compose before release.

## Current limitations

This MVP does not include speaker diarization UI, summary generation, action items,
authentication, public deployment, live transcription, Redis, Celery, fine-tuning, waveform
editing, or multi-worker GPU scheduling. It deliberately keeps uploads, PostgreSQL, the frontend,
and GPU inference on a loopback-only local Compose network.
