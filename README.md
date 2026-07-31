# VietMeet AI

**A local-first web application for turning Vietnamese meeting audio into editable, timestamped transcripts.**

VietMeet AI accepts meeting recordings, processes them asynchronously with a local
`faster-whisper` model, and provides a browser workspace for reviewing audio, searching and
editing transcript segments, exporting results, and managing recordings.

<!-- Add a verified screenshot or short demo GIF of the current application here. -->

## Overview

Meeting recordings are useful only when people can revisit the right moment quickly. VietMeet AI
turns Vietnamese WAV, MP3, and M4A files into timestamped transcript segments, then keeps the
audio, transcript, processing state, and recording lifecycle in one local workspace.

The project is designed for developers and technical users who want a self-hosted Vietnamese
speech-to-text workflow with a visible processing pipeline. It uses a FastAPI API, PostgreSQL-backed
jobs, FFmpeg normalization, and a separate worker so uploads return promptly while transcription
runs in the background.

## Key Features

### Recording and workspace management

- Upload WAV, MP3, or M4A audio with an optional title. The default server-side limit is 100 MiB.
- Queue two browser uploads at once by default, with per-file progress plus cancel, retry, and
  remove controls.
- Track queued, running, completed, and failed transcription jobs with stage-aware progress,
  including a distinct no-speech outcome.
- Browse active recordings, inspect a recording detail page, archive and restore terminal records,
  or permanently delete a recording and its local artifacts.
- Filter, search, sort, paginate, and bulk archive or delete recordings from the library.
- Retry a failed recording after validating that its original audio is still available.

### Transcript experience

- Play the stored audio with byte-range support; select a transcript segment to seek to its
  timestamp and follow the currently playing segment.
- Search transcript text in the browser, navigate among matches, and keep the active result in
  view.
- Edit the text of completed transcript segments while retaining the original recognized text and
  an edited-state indicator.
- Export a completed transcript as timestamped TXT, SubRip (`.srt`), or JSON.
- Persist a light or dark interface preference in the browser and check the local API health from
  the settings page.

### Speech-to-text pipeline

- Validate upload content with `ffprobe` rather than trusting MIME types or filenames, then store
  it under a server-generated UUID key.
- Normalize audio with FFmpeg to verified mono, 16 kHz PCM WAV before inference.
- Run Vietnamese `faster-whisper` inference with configurable model, device, compute type, VAD,
  beam size, timeout, and bounded chunking settings.
- Merge chunk-level output back onto the original audio timeline and persist the transcript and
  terminal job state atomically.

### Operational foundations

- Use PostgreSQL FIFO job claims with `FOR UPDATE SKIP LOCKED`; job progress is persisted rather
  than held in process memory.
- Restrict the local worker to one process-level PostgreSQL advisory lock, which makes ownership of
  the loaded model and optional GPU explicit.
- Provide CPU and optional NVIDIA GPU Docker Compose configurations, with a persistent model-cache
  volume for the worker.

## Example Workflow

1. Upload a Vietnamese meeting recording from the web workspace and optionally name it.
2. The API validates and stores the original file, creates a meeting and a pending job, then returns
   immediately.
3. The worker claims the job, converts the audio to canonical WAV, runs VAD and speech recognition,
   then writes timestamped segments to PostgreSQL.
4. The browser polls the job status and opens the completed recording. A no-speech recording is
   represented as a completed transcript with no segments.
5. Review audio and transcript together, search or correct individual segments, download an export,
   archive the recording, or delete its local data.

## How It Works

```mermaid
flowchart LR
    B[Browser] --> W[React web client]
    W -->|/api| A[FastAPI API]
    A -->|meeting metadata & job| P[(PostgreSQL)]
    A -->|validated original audio| S[(Private local storage)]

    P -->|FIFO claim| X[STT worker]
    X -->|read/write audio| S
    X --> F[FFmpeg / ffprobe]
    F --> T[faster-whisper]
    T -->|timestamped transcript & status| P
```

The Compose deployment serves the built React application through Nginx, which proxies `/api` to
FastAPI. In local frontend development, Vite proxies the same path to the API at port `8000`.

### Processing lifecycle

```text
upload validation
  -> pending / queued
  -> audio_preprocessing
  -> audio_preprocessed
  -> speech_to_text
  -> transcript_merge
  -> transcript_persistence
  -> completed / transcript_completed | completed / no_speech | failed
```

The API does not load the speech model. The worker lazily initializes its process-local model on
the first claimed job and reuses it for later jobs. If the worker starts after an interruption, jobs
left in the running state are marked as interrupted instead of being silently retried.

## AI / Speech-to-Text Pipeline

| Stage | Implementation |
| --- | --- |
| Input | Valid WAV, MP3, or M4A uploads; default maximum size is 100 MiB. |
| Validation and storage | Streaming upload limit, filename sanitization, `ffprobe` verification, and UUID-keyed private local storage. |
| Preprocessing | FFmpeg produces mono, 16 kHz, signed 16-bit PCM WAV and `ffprobe` verifies the generated file. The default maximum duration is four hours. |
| Inference | `faster-whisper` runs with Vietnamese (`vi`) as the configured language. Default local settings use the `small` model on CPU with `int8` compute. |
| Long audio | Built-in VAD and configurable 300-second windows with 5-second overlap are enabled by default. Segment timestamps are restored to the source timeline and overlaps are reconciled. |
| Output | Ordered segments with start/end timestamps and text are saved to PostgreSQL. The recognized language and model name are returned with the transcript. |

The repository integrates an external Whisper implementation; it does not train or fine-tune a
speech model.

## Architecture and Technical Choices

| Area | Approach | Why it matters |
| --- | --- | --- |
| HTTP API | FastAPI with Pydantic schemas and explicit client-safe errors | Separates synchronous validation from long-running STT work. |
| Job processing | PostgreSQL job table, FIFO claim query, `SKIP LOCKED`, and an advisory lock | Provides durable job state and avoids two local workers owning the same model/GPU. |
| Persistence | SQLAlchemy models and Alembic migrations | Keeps meetings, jobs, transcript segments, and archival state versioned in PostgreSQL. |
| Audio handling | FFmpeg / ffprobe with canonical WAV output | Gives the STT layer a predictable input format and verifies media before and after conversion. |
| Transcript integrity | Absolute timestamp merging and atomic transcript replacement | Prevents partial transcript writes from being presented as completed work. |
| Browser delivery | React + TypeScript + Vite; Nginx in Compose | Supports fast local iteration and same-origin API requests in the containerized stack. |

## Tech Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Web client | React 19, TypeScript, Vite | Recording workspace, upload queue, job progress, and transcript UI. |
| API | FastAPI, Pydantic, Uvicorn | REST endpoints, upload validation, job status, transcript and audio access. |
| Background processing | Python 3.11, `faster-whisper` | Local Vietnamese speech recognition and long-audio processing. |
| Media | FFmpeg and ffprobe | Audio validation, normalization, and metadata verification. |
| Data | PostgreSQL 16, SQLAlchemy 2, Alembic | Durable meetings, jobs, transcript segments, and schema migrations. |
| Containers | Docker Compose, Nginx | Local multi-service stack and static frontend delivery. |
| Quality tooling | Pytest, Vitest, Testing Library, Ruff | Backend and frontend automated checks. |

## Quick Start

### Prerequisites

For the containerized setup:

- Docker Desktop or Docker Engine with Docker Compose v2.

For direct local development:

- Python 3.11
- Node.js 22
- PostgreSQL 16
- FFmpeg and `ffprobe`

### Run the containerized CPU stack

```bash
git clone https://github.com/QuangVuDuc006/VietMeet-ai.git vietmeet-ai
cd vietmeet-ai
cp .env.example .env
docker compose up --build
```

On Windows PowerShell, replace the copy command with:

```powershell
Copy-Item .env.example .env
```

Compose starts PostgreSQL, runs Alembic migrations, starts the API and a single STT worker, and
serves the web client through Nginx. Open [http://localhost:3000](http://localhost:3000). The API
is available at [http://localhost:8000](http://localhost:8000), with interactive documentation at
[http://localhost:8000/docs](http://localhost:8000/docs).

The model is downloaded on first use. Stop the stack with `docker compose down`.

### Optional GPU worker

The GPU override changes only the worker to CUDA with `float16` compute. It requires a compatible
NVIDIA driver and NVIDIA Container Toolkit.

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build --force-recreate
```

### Run services directly for development

Create the root environment file, start PostgreSQL, then install the backend:

```powershell
Copy-Item .env.example .env
docker compose up -d db

Set-Location backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn vietmeet.api.main:app --reload
```

In a second terminal, activate the same backend environment and run the worker:

```powershell
Set-Location backend
.\.venv\Scripts\Activate.ps1
python scripts/run_stt_worker.py
```

In a third terminal, run the frontend development server:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). On macOS or Linux, use `cp .env.example .env`
and activate the Python environment with `source .venv/bin/activate`.

### Build the frontend

```bash
cd frontend
npm run build
```

The Docker frontend image also performs this build and serves the resulting static files through
Nginx.

## Configuration

Copy [`.env.example`](.env.example) to `.env` and adjust values for the local environment. The
following settings are the ones most likely to be changed. Do not commit real credentials or model
cache paths.

| Variable | Required | Description | Safe example / default |
| --- | --- | --- | --- |
| `DATABASE_URL` | No (local default) | SQLAlchemy connection string used by the API, worker, and Alembic. | `postgresql+psycopg://vietmeet:vietmeet@localhost:5432/vietmeet` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | No (Compose defaults) | Initializes the PostgreSQL container. | `vietmeet` / `vietmeet` / `vietmeet` |
| `UPLOAD_DIRECTORY`, `PROCESSED_AUDIO_DIR` | No | Private directories for originals and normalized WAV files. | `storage/uploads`, `storage/processed` |
| `MAX_UPLOAD_SIZE_BYTES` | No | Streaming upload limit enforced by the API. | `104857600` |
| `MAX_AUDIO_DURATION_SECONDS` | No | Maximum duration accepted after preprocessing. | `14400` |
| `FFMPEG_BINARY`, `FFPROBE_BINARY`, `FFMPEG_TIMEOUT_SECONDS` | No | Media-tool locations and preprocessing timeout. | `ffmpeg`, `ffprobe`, `300` |
| `WHISPER_MODEL_SIZE` | No | Compatible faster-whisper model to load in the worker. | `small` |
| `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | No | Inference device and precision. | `cpu`, `int8` |
| `WHISPER_LANGUAGE`, `WHISPER_BEAM_SIZE`, `WHISPER_TIMEOUT_SECONDS` | No | Recognition language, decoder beam size, and job timeout. | `vi`, `5`, `1800` |
| `WHISPER_MODEL_CACHE_DIR` | No | Optional persistent model-download directory. | Empty uses the library default. |
| `STT_VAD_*`, `STT_CHUNK_*` | No | VAD and long-audio chunking controls. | VAD enabled; 300-second chunks with 5-second overlap. |
| `STT_WORKER_POLL_SECONDS` | No | Delay between empty-queue polls. | `1` |
| `CORS_ALLOWED_ORIGINS` | No | Explicit JSON allowlist for browser origins in direct local development. | `["http://localhost:5173"]` |

The Compose configuration supplies container-specific storage paths and database hostnames. Keep
the root `.env` file when switching between direct development and Compose so those values can be
adjusted in one place.

## Using the API

The web client is the primary interface, but the REST API is documented at `/docs`. A typical
request flow is:

```bash
# Create a meeting and receive a queued job (macOS/Linux curl syntax)
curl -X POST http://localhost:8000/api/v1/meetings \
  -F "file=@meeting.wav" \
  -F "title=Weekly sync"

# Poll the returned job ID
curl http://localhost:8000/api/v1/jobs/<job-id>

# Read its completed transcript
curl http://localhost:8000/api/v1/meetings/<meeting-id>/transcript
```

On PowerShell, use `curl.exe` in place of `curl`. The API also supports listing meetings, audio
streaming, archive/restore, retrying failed meetings, deleting terminal meetings, editing a
transcript segment, and exporting `txt`, `srt`, or `json`.

## Testing and Evaluation

Run the backend checks from `backend/`:

```powershell
ruff check .
ruff format --check .
pytest
```

Run the frontend checks from `frontend/`:

```powershell
npm run lint
npm run typecheck
npm test
npm run build
```

Backend tests cover models, upload and preprocessing behavior, job processing, API routes,
transcript persistence, exports, and evaluation utilities. Frontend tests cover API parsing, UI
components, upload queue behavior, navigation, and transcript interactions. FFmpeg-specific tests
skip when the required local media tools are unavailable.

### Offline Vietnamese STT baseline

The repository includes a persistence-free evaluation runner and versioned manifests for offline
speech-to-text comparison. Its documented 100-sample VIVOS test-split baseline used
`faster-whisper` 1.2.1 with the `small` model, CUDA, `float16`, Vietnamese, and beam size 5:

| Metric | Result |
| --- | ---: |
| Strict WER / CER | 28.16% / 12.54% |
| Normalized WER / CER | 21.75% / 10.67% |
| Semantic-normalized WER / CER | 21.13% / 10.01% |
| Real-time factor | 0.0870 |
| Evaluated audio / failed samples | 379.380 s / 0 |

See the [baseline methodology and limitations](docs/benchmarks/stt_vivos_baseline.md) and the
[VAD and chunking comparison](docs/benchmarks/stt_vad_comparison.md). The VIVOS benchmark uses
clean read speech, so it is a reproducible integration baseline rather than a measure of real
meeting transcription accuracy.

To run an evaluation, prepare a manifest and audio dataset as described in
[the dataset guide](backend/benchmarks/datasets/stt_baseline/README.md), then run from `backend/`:

```powershell
python scripts/evaluate_stt.py `
  --manifest benchmarks/datasets/stt_baseline/manifest_vivos_100_seed42.jsonl `
  --model-size small `
  --device cuda `
  --compute-type float16 `
  --language vi `
  --beam-size 5 `
  --dataset-version <dataset-version> `
  --output-dir artifacts/evaluation
```

No evaluation audio or reference transcripts are bundled with the repository.

## Project Structure

```text
vietmeet-ai/
├── backend/
│   ├── src/vietmeet/api/       # FastAPI application, routes, schemas, and database models
│   ├── src/vietmeet/audio/     # Upload validation and FFmpeg preprocessing
│   ├── src/vietmeet/stt/       # Queue, worker, Whisper integration, chunking, persistence
│   ├── src/vietmeet/evaluation/ # Offline STT evaluation utilities
│   ├── migrations/             # Alembic database revisions
│   ├── scripts/                # Worker and evaluation command-line entry points
│   └── tests/                  # Unit and integration tests
├── frontend/
│   └── src/                    # React workspace, hooks, API client, and feature components
├── docs/                       # Architecture, benchmark, API, guide, and roadmap documents
├── storage/                    # Local private audio storage mounts (development)
├── docker-compose.yml          # CPU Compose stack
├── docker-compose.gpu.yml      # Optional GPU worker override
└── .env.example                # Local configuration template
```

## Roadmap

The product roadmap documents the next stages for VietMeet AI. The most relevant planned
directions are:

- Add user accounts, ownership, and authorization for multi-user workspaces.
- Move local audio artifacts toward object storage, quotas, and configurable retention policies.
- Extend job operations with scheduled retries, dead-letter handling, worker health, and broader
  deployment observability.
- Add speaker diarization and speaker-aware transcript review.
- Build transcript-grounded summaries, action items, semantic search, and meeting Q&A with source
  references.

See the detailed [product roadmap](docs/roadmap/VIETMEET_PRODUCT_ROADMAP.md).

## Known Limitations

- The current stack is intended for local, single-node use and its Compose ports bind to loopback
  interfaces by default.
- The workspace has no authentication or multi-user authorization layer; do not expose an
  unauthenticated instance to untrusted networks.
- Uploaded originals and normalized audio use local filesystem storage in the default setup.
- The worker deliberately owns one model and processes one claimed job at a time; speaker
  diarization, live transcription, summaries, and action items are not part of the current scope.

<!-- Add contributing guidance when a contribution workflow is defined. -->
<!-- Add license information when the project owner selects a license. -->
