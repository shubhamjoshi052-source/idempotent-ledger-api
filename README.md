# Idempotent Ledger API

A backend ledger service built with **FastAPI**, **Pydantic**, and **SQLAlchemy** supporting double-entry transfers, idempotent retries, payload conflict detection (`409 Conflict`), and optional Redis locking/caching.

## Key Features

- **Double-Entry Accounting:** Transfers record paired `debit` and `credit` ledger entries and update account balances atomically within a single database transaction.
- **Idempotency & Conflict Protection:** Replaying a request with the same `Idempotency-Key` and identical payload safely returns the original response; reusing the same key with a modified payload returns `409 Conflict`.
- **Zero-Docker Local Default + External DB Support:** Defaults to local SQLite (`sqlite:///./ledger.db`) when `DATABASE_URL` is unset, and connects to PostgreSQL (or another supported SQL database) when `DATABASE_URL` is configured.
- **Docker Support:** Includes `Dockerfile` and `docker-compose.yml` for running the API alongside external services.
- **Interactive Demo UI & API Docs:** Includes a browser console (`app/static/index.html`) and interactive OpenAPI/Swagger documentation at `/docs`.

## Tech Stack

- **Framework:** FastAPI, Uvicorn
- **Validation & Persistence:** Pydantic, SQLAlchemy
- **Databases & Caching:** SQLite (default), PostgreSQL, Redis (optional)
- **Tooling & Testing:** `uv`, `pytest`, Docker

## Quick Start (Local Development)

1. **Clone the repository and enter the project folder:**
   ```powershell
   git clone [https://github.com/YOUR_USERNAME/YOUR_REPO_NAME.git](https://github.com/YOUR_USERNAME/YOUR_REPO_NAME.git)
   cd "YOUR_REPO_NAME"