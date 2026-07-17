# VietMeet AI

VietMeet AI is a Vietnamese meeting transcription and intelligence platform. This Sprint 1
foundation contains the FastAPI service, secure private audio upload, PostgreSQL and SQLAlchemy
configuration, Alembic migration tooling, and test/lint setup. Audio conversion, transcription,
and meeting intelligence features are intentionally deferred.

## Prerequisites

- Python 3.11
- Docker and Docker Compose (for the containerized setup)
- FFmpeg, including the `ffprobe` executable (for local audio validation)

Confirm that the local probe is available before starting the API:

```powershell
ffprobe -version
```

The Docker image installs FFmpeg automatically. If `ffprobe` is missing or `FFPROBE_BINARY`
points to an invalid executable, uploads fail with a client-safe internal configuration error;
the health endpoint remains available.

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
limit during the write, and validates the container and audio stream with `ffprobe`. Uploaded
files are not mounted as static content or exposed through a download route.

Configure storage and validation with `UPLOAD_DIRECTORY`, `MAX_UPLOAD_SIZE_BYTES`, and
`FFPROBE_BINARY`. `audio_path` stores a filename relative to the configured private upload
directory, while the sanitized client filename is retained only as meeting metadata.

A successful upload returns HTTP 201:

```json
{
  "meeting_id": "<uuid>",
  "job_id": "<uuid>",
  "status": "pending"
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

The initial revision creates `meetings`, `processing_jobs`, and `transcript_segments`. Foreign
keys and check constraints enforce job progress, transcript timing and confidence, unique
segment ordering per meeting, and deletion cascades.

## Quality checks

```powershell
ruff check .
ruff format --check .
pytest
```

The portable model and upload tests use an isolated in-memory SQLite database and temporary
upload directories. They cover SQL-standard constraints, ORM behavior, streaming limits,
filename safety, cleanup, and transaction rollback; they do not represent PostgreSQL-specific
coverage. Run migrations and a real upload against the Compose PostgreSQL service before release
validation.

## Current scope

This MVP does not implement audio conversion or normalization, speech-to-text execution, Redis,
background jobs, speaker diarization, a frontend, or meeting summarization.
