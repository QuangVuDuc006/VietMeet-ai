# VietMeet AI

VietMeet AI is a Vietnamese meeting transcription and intelligence platform. This Sprint 1
foundation contains the FastAPI service, secure private audio upload, canonical audio
preprocessing, PostgreSQL and SQLAlchemy configuration, Alembic migration tooling, and test/lint
setup. Transcription and meeting intelligence features are intentionally deferred.

## Prerequisites

- Python 3.11
- Docker and Docker Compose (for the containerized setup)
- FFmpeg, including the `ffprobe` executable (for local validation and preprocessing)

Confirm that both local commands are available before starting the API:

```powershell
ffmpeg -version
ffprobe -version
```

The Docker image installs the distribution's compact FFmpeg package, which supplies both
commands. Missing or incorrectly configured executables produce client-safe errors; subprocess
output and private storage paths are never returned by the API.

## Local setup

Create and activate a virtual environment, install the project with development dependencies,
and copy the example environment file:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

On macOS or Linux, activate the environment with `source .venv/bin/activate` and copy the file
with `cp .env.example .env`.

Start PostgreSQL, apply migrations, and run the API:

```powershell
docker compose up -d db
alembic upgrade head
uvicorn apps.api.main:app --reload
```

`DATABASE_URL` is the single source of truth for both the application and Alembic. It must be a
SQLAlchemy URL using psycopg 3, such as
`postgresql+psycopg://user:password@localhost:5432/vietmeet`.

The API is available at <http://localhost:8000>. Its health endpoint is
<http://localhost:8000/health>, and interactive API documentation is at
<http://localhost:8000/docs>.

## Audio upload

Create a meeting by sending private audio as multipart form data:

```powershell
curl.exe -X POST http://localhost:8000/api/v1/meetings `
  -F "file=@meeting.wav" `
  -F "title=Weekly sync"
```

The `file` field is required; `title` is optional and limited to 255 characters. Valid WAV, MP3,
and M4A files up to 100 MiB are accepted. The application does not rely on the client-provided
MIME type: it streams the body to private storage under a generated UUID filename, enforces the
limit during the write, and validates the container and audio stream with `ffprobe`. It then uses
FFmpeg to generate a WAV containing mono, 16,000 Hz, signed 16-bit little-endian PCM, with video
streams ignored and metadata stripped. Originals and processed files are private application
data and are not exposed through a download route.

Configure storage and validation with `UPLOAD_DIRECTORY`, `PROCESSED_AUDIO_DIR`,
`MAX_UPLOAD_SIZE_BYTES`, `MAX_AUDIO_DURATION_SECONDS`, `FFMPEG_BINARY`, `FFPROBE_BINARY`, and
`FFMPEG_TIMEOUT_SECONDS`. Database paths are relative server-generated storage keys, never
absolute host paths. A single `<meeting UUID>.wav` is regenerated atomically, so repeat processing
does not accumulate duplicates. The sanitized client filename is retained only as display
metadata.

A successful upload returns HTTP 201:

```json
{
  "meeting_id": "<uuid>",
  "job_id": "<uuid>",
  "status": "processing",
  "stage": "audio_preprocessed",
  "audio": {
    "duration_seconds": 123.45,
    "sample_rate": 16000,
    "channels": 1,
    "codec": "pcm_s16le"
  }
}
```

## Docker Compose

Run the API and PostgreSQL together:

```powershell
docker compose up --build
```

To apply the database migration in the Compose environment:

```powershell
docker compose run --rm api alembic upgrade head
```

The initial revision creates `meetings`, `processing_jobs`, and `transcript_segments`. Revision
`0002_audio_preprocessing` adds the processed storage key and verified audio properties, with
positive-value constraints. Foreign keys and other constraints continue to enforce job progress,
transcript timing and confidence, unique segment ordering per meeting, and deletion cascades.

## Quality checks

```powershell
ruff check .
ruff format --check .
pytest
```

The portable model and upload tests use an isolated in-memory SQLite database and temporary
upload directories. They cover SQL-standard constraints, ORM behavior, streaming limits,
filename safety, atomic preprocessing, metadata parsing, cleanup, failure state, and transaction
rollback. Real FFmpeg tests generate short fixtures at runtime and skip cleanly when the local
tools or a fixture encoder are unavailable. The SQLite tests do not represent PostgreSQL-specific
coverage; run migrations and a real upload against the Compose PostgreSQL service before release
validation.

## Current scope

The current pipeline is `upload -> validation -> canonical WAV preprocessing`. Preprocessing runs
synchronously for this MVP and leaves the job in the `running` state at the `audio_preprocessed`
stage (30%); it does not mark transcription complete. This MVP does not implement speech-to-text,
normalization, silence removal, VAD, chunking, Redis, background jobs, speaker diarization, a
frontend, or meeting summarization.
