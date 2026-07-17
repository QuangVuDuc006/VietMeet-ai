# VietMeet AI

VietMeet AI is a Vietnamese meeting transcription and intelligence platform. This Sprint 1
foundation contains the FastAPI service, PostgreSQL and SQLAlchemy configuration, Alembic
migration tooling, and test/lint setup. Audio processing and meeting intelligence features are
intentionally deferred.

## Prerequisites

- Python 3.11
- Docker and Docker Compose (for the containerized setup)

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

The API is available at <http://localhost:8000>. Its health endpoint is
<http://localhost:8000/health>, and interactive API documentation is at
<http://localhost:8000/docs>.

## Docker Compose

Run the API and PostgreSQL together:

```powershell
docker compose up --build
```

## Quality checks

```powershell
ruff check .
ruff format --check .
pytest
```

## Current scope

This foundation does not yet implement audio upload, speech-to-text execution, Redis,
speaker diarization, a frontend, or meeting summarization.
