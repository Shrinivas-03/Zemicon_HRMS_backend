# Zemicon Workspace API

Minimal FastAPI project for the Zemicon Workspace employee management system.

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)

## Setup

```bash
uv sync
```

## Run locally

```bash
uv run uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`. The health endpoint is at
`/health`, and the Swagger UI is at `/docs`.
