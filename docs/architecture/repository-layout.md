# Repository layout

VietMeet keeps deployable Python code under one import namespace, `vietmeet`, so API, audio,
speech-to-text, and evaluation modules cannot collide with generic top-level package names.

```text
frontend/       React/Vite web application
backend/        FastAPI and STT service
  src/vietmeet/ API, audio, STT, and evaluation implementation
  benchmarks/   Versioned configs and public manifests; private media remains ignored
  migrations/   Alembic database revisions
  scripts/      Thin command-line entry points; reusable logic belongs in src/vietmeet/
  tests/        Unit and integration tests
  pyproject.toml Python dependencies and test/lint configuration
docs/           Product, operational, benchmark, architecture, and development documentation
storage/        Ignored local runtime uploads and processed audio
docker-compose.yml  Local FE + BE orchestration
```

## Placement rules

- Add reusable Python code only under `backend/src/vietmeet/`.
- Add a command-line wrapper under `backend/scripts/` only when it delegates to reusable package code.
- Keep benchmark code in `src/vietmeet/evaluation/`; keep benchmark datasets and configuration in
  `backend/benchmarks/`.
- Keep customer audio, annotation bundles, credentials, model caches, generated reports, and other
  runtime data outside Git. Local development paths are configured through environment variables.
- Keep durable, user-facing documentation under `docs/`. Development plans and historical task
  records belong under `docs/development/`.
