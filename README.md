# Idempotent Ledger API

A backend ledger service built with **FastAPI**, **Pydantic**, and **SQLAlchemy** supporting double-entry transfers, idempotent retries, payload conflict detection (`409 Conflict`), and optional Redis locking/caching.

## Key Features
- **Double-Entry Accounting:** Transfers record paired `debit` and `credit` entries and update account balances atomically.
- **Idempotency & Conflict Protection:** Replaying a request with the same `Idempotency-Key` and identical payload returns the prior result safely; reusing the same key with a modified payload returns `409 Conflict`.
- **Zero-Docker Local Default + External DB Support:** Defaults to local SQLite (`sqlite:///./ledger.db`) when `DATABASE_URL` is unset, and can connect to PostgreSQL (or another supported SQL database) via `DATABASE_URL`.
- **Interactive Demo UI & Docs:** Includes a browser console (`app/static/index.html`) and OpenAPI/Swagger docs at `/docs`.

## Quick Start (Local Development with SQLite)

1. **Activate your virtual environment (PowerShell):**
   ```powershell
   & ".\.venv\Scripts\Activate.ps1"