# HUB Connect API

![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)
![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.135.1-green.svg)

[한국어](README.md) | [English](README_EN.md)

HUB Connect API is a FastAPI service that combines Hugging Face and Kaggle model/dataset access with S3-compatible storage management behind a single API.

## What It Does

- Search Hugging Face / Kaggle models and fetch details, files, and downloads
- Fetch Hugging Face / Kaggle tags with background cache warmup/refresh
- Search Hugging Face / Kaggle datasets and download files or snapshots
- Manage buckets, folders, and objects on S3-compatible storage
- Authenticate admin users with JWT
- Enable resumable uploads with Tus when Redis is configured
- Expose `/health`, `/cache/status`, `/cache/refresh`, and `/docs`

## Current Support

| Target | Status | Notes |
|---|---|---|
| Hugging Face models | Supported | Main feature set is implemented |
| Hugging Face datasets | Supported | Search, info, file listing, downloads |
| Kaggle models | Supported | Handle format `owner/model/framework[/variation]`, credentials required |
| Kaggle datasets | Supported | Search, info, file listing, downloads |
| S3-compatible storage | Supported | AWS S3 and Ceph-style configuration |
| Redis + Tus uploads | Optional | Enabled only when Redis is configured |

## Tech Stack

- Python 3.12
- FastAPI 0.135.1, Uvicorn
- Pydantic v2, pydantic-settings
- httpx, aiohttp
- aiobotocore, aiofiles
- redis asyncio client
- tuspyserver
- pytest, pytest-asyncio, httpx
- Docker, Docker Compose

## Compatibility

- Local runtime: Python 3.12
- Docker image: based on `python:3.12-slim`
- `docker-compose.yml` uses `network_mode: host`, so it is better suited to Linux/WSL environments
- Redis is optional, but required for Tus resumable uploads and related large-upload features

## Quick Start

### 1. Prepare Environment Variables

```bash
cp .env.sample .env
```

Minimum values to review:

```env
HF_API_TOKEN=your_huggingface_token
# Required. The server refuses to start with example text or fewer than 32 bytes.
# Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"
SECRET_KEY=

# Kaggle (optional; API tokens require Python 3.11+): market=kaggle returns 503 when unset
KAGGLE_API_TOKEN=
# Set only when using legacy authentication
KAGGLE_USERNAME=
KAGGLE_KEY=

ADMIN_USERNAME=admin
# development only on local machines. Empty means production rules apply.
ENVIRONMENT=development
# Required in production (bcrypt): python scripts/generate_password_hash.py
ADMIN_PASSWORD_HASH=
# Used only with ENVIRONMENT=development. 15+ characters
ADMIN_PASSWORD=

STORAGE_TYPE=aws
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=ap-northeast-2
```

- Outside `ENVIRONMENT=development`, `ADMIN_PASSWORD_HASH` is required and a plain-text `ADMIN_PASSWORD` stops startup.
- The `download_dir` query only accepts a relative path under `DOWNLOAD_BASE_DIR`. With `DOWNLOAD_BASE_DIR` empty, `download_dir` requests return 400.
- `/docs`, `/redoc` and `/openapi.json` are served only with `ENVIRONMENT=development`. Set `API_DOCS_ENABLED=true` if a server outside development really needs them.
- Behind a gateway or reverse proxy, put its address in `FORWARDED_ALLOW_IPS`. `X-Forwarded-For` is trusted only from those peers; other requests are rate-limited by their connection address. Login has its own limit of 10 per minute per client.
- Request bodies over `MAX_UPLOAD_SIZE` (default 10 GB) get 413. Login successes and failures go to `logs/audit.log` and the console (never the password).
- For Ceph, set `STORAGE_TYPE=ceph` and the `CEPH_*` variables.
- For Redis/Tus, set `REDIS_HOST`, `REDIS_PORT` and `REDIS_PASSWORD`. Outside development the API refuses to start without `REDIS_PASSWORD`, and the Redis service in `docker-compose.yml` will not start without it either. That Redis disables the `default` user; the app logs in as `hub-connect`, limited to `PING`, `INFO`, `GET` and `SET` on `tus_upload:*` keys.

### 2. Run Locally

```bash
pip install -r requirements.txt
python run.py
```

Endpoints:

- Swagger UI: `http://localhost:8001/docs` (with `ENVIRONMENT=development`)
- ReDoc: `http://localhost:8001/redoc` (with `ENVIRONMENT=development`)
- Health: `http://localhost:8001/health`

### 3. Run with Docker

```bash
sudo chown -R 10001:10001 logs data   # the container runs as uid 10001 (non-root)
docker-compose up -d
```

Notes:

- The current Compose file assumes host networking.
- On Docker Desktop for macOS/Windows, networking behavior may differ from Linux.

## Authentication

Login:

```bash
curl -X POST http://localhost:8001/api/v1/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin&password=<admin-password>"
```

Generate a password hash:

```bash
python scripts/generate_password_hash.py   # prompts for the password (15+ characters)
```

## Main API Areas

- `POST /api/v1/auth/login`
- `GET /api/v1/models`
- `GET /api/v1/models/{model_id}`
- `GET /api/v1/models/{model_id}/files`
- `GET /api/v1/models/{model_id}/download`
- `GET /api/v1/tags`
- `GET /api/v1/tags/{group}`
- `GET /api/v1/tags/{group}/all`
- `GET /api/v1/datasets`
- `GET /api/v1/datasets/{repo_id}/info`
- `GET /api/v1/datasets/{repo_id}/files`
- `GET /api/v1/datasets/{repo_id}/download`
- `GET /api/v1/buckets`
- `POST /api/v1/buckets`
- `GET /api/v1/uploads`
- `GET /api/v1/tus/health`

For full request/response details, use `/docs` as the source of truth.

## Tests

```bash
pip install -r requirements-dev.txt   # pytest and benchmark deps (not in the image)
pytest
pytest --cov=app tests/
```

## Project Layout

```text
app/
  api/        # FastAPI routers
  core/       # config, logging, auth
  middleware/ # shared middleware
  schemas/    # response schemas
  services/   # integrations and business logic
  utils/      # helpers
tests/        # pytest suite
scripts/      # utility scripts
```
