# Repository layout

VietMeet keeps deployable Python code under one import namespace, `vietmeet`, so API, audio,
speech-to-text, and evaluation modules cannot collide with generic top-level package names.

```text
src/vietmeet/
  api/          FastAPI application, HTTP contracts, persistence models, and configuration
  audio/        Upload validation and canonical audio preprocessing
  stt/          Whisper adapter, chunking, queue, persistence, and worker workflow
  evaluation/   Offline STT and real-meeting benchmark implementation

benchmarks/
  configs/      Versioned benchmark configuration
  datasets/     Public manifests and dataset instructions; private media remains ignored

frontend/       React/Vite web application
migrations/     Alembic database revisions
scripts/        Thin command-line entry points; reusable logic belongs in src/vietmeet/
tests/          Unit and integration tests
docs/           Product, operational, benchmark, architecture, and development documentation
storage/        Ignored local runtime uploads and processed audio
```

## Placement rules

- Add reusable Python code only under `src/vietmeet/`.
- Add a command-line wrapper under `scripts/` only when it delegates to reusable package code.
- Keep benchmark code in `src/vietmeet/evaluation/`; keep benchmark datasets and configuration in
  `benchmarks/`.
- Keep customer audio, annotation bundles, credentials, model caches, generated reports, and other
  runtime data outside Git. Local development paths are configured through environment variables.
- Keep durable, user-facing documentation under `docs/`. Development plans and historical task
  records belong under `docs/development/`.
