from fastapi import FastAPI, Request, status
from pathlib import Path
from fastapi.responses import JSONResponse, FileResponse

from app.api.routes.transfers import router as transfers_router
from app.services.idempotency import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
)
from app.services.transfer_service import (
    AccountNotFoundError,
    CurrencyMismatchError,
    InactiveAccountError,
    InsufficientFundsError,
    LedgerDomainError,
)

app = FastAPI(
    title="Idempotent Ledger API",
    version="0.1.0",
    description="Double-entry ledger service with Idempotency-Key and concurrency lock support.",
)


@app.exception_handler(AccountNotFoundError)
async def handle_not_found(_: Request, exc: AccountNotFoundError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"error": "account_not_found", "detail": str(exc)},
    )


@app.exception_handler(IdempotencyConflictError)
async def handle_idempotency_conflict(_: Request, exc: IdempotencyConflictError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"error": "idempotency_conflict", "detail": str(exc)},
    )


@app.exception_handler(IdempotencyInProgressError)
async def handle_idempotency_in_progress(_: Request, exc: IdempotencyInProgressError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"error": "idempotency_in_progress", "detail": str(exc)},
    )


@app.exception_handler(InsufficientFundsError)
async def handle_insufficient_funds(_: Request, exc: InsufficientFundsError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"error": "insufficient_funds", "detail": str(exc)},
    )


@app.exception_handler(CurrencyMismatchError)
@app.exception_handler(InactiveAccountError)
@app.exception_handler(LedgerDomainError)
async def handle_domain_error(_: Request, exc: LedgerDomainError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"error": "ledger_rule_violation", "detail": str(exc)},
    )


app.include_router(transfers_router)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")