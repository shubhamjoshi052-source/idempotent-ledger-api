from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel

from app.api.deps import get_transfer_service
from app.models.ledger import EntryDirection
from app.schemas.transfer import (
    AccountCreateRequest,
    AccountResponse,
    TransferCreateRequest,
    TransferResponse,
)
from app.services.transfer_service import TransferService

router = APIRouter(tags=["ledger"])


class LedgerEntryResponse(BaseModel):
    id: UUID
    transfer_id: UUID
    account_id: UUID
    direction: str
    amount: Decimal
    created_at: datetime


@router.post(
    "/accounts",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_account(
    payload: AccountCreateRequest,
    service: Annotated[TransferService, Depends(get_transfer_service)],
) -> AccountResponse:
    account = service.create_account(
        owner_name=payload.owner_name,
        currency=payload.currency,
        initial_balance=payload.initial_balance,
    )
    return AccountResponse.model_validate(account)


@router.get(
    "/accounts/{account_id}",
    response_model=AccountResponse,
    status_code=status.HTTP_200_OK,
)
def get_account(
    account_id: UUID,
    service: Annotated[TransferService, Depends(get_transfer_service)],
) -> AccountResponse:
    account = service.repository.get_account(account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account {account_id} not found.",
        )
    return AccountResponse.model_validate(account)


@router.get(
    "/accounts/{account_id}/entries",
    response_model=list[LedgerEntryResponse],
    status_code=status.HTTP_200_OK,
)
def get_account_entries(
    account_id: UUID,
    service: Annotated[TransferService, Depends(get_transfer_service)],
    direction: EntryDirection | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[LedgerEntryResponse]:
    account = service.repository.get_account(account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account {account_id} not found.",
        )

    entries = service.repository.get_entries_for_account(account_id)
    if direction is not None:
        entries = [entry for entry in entries if entry.direction == direction]

    paginated_entries = entries[offset : offset + limit]
    return [
        LedgerEntryResponse(
            id=entry.id,
            transfer_id=entry.transfer_id,
            account_id=entry.account_id,
            direction=entry.direction.value,
            amount=entry.amount,
            created_at=entry.created_at,
        )
        for entry in paginated_entries
    ]


@router.post(
    "/transfers",
    response_model=TransferResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_transfer(
    payload: TransferCreateRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    service: Annotated[TransferService, Depends(get_transfer_service)],
) -> TransferResponse:
    return service.execute_transfer_idempotent(
        request=payload,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/accounts",
    response_model=list[AccountResponse],
    status_code=status.HTTP_200_OK,
)
def list_accounts(
    service: Annotated[TransferService, Depends(get_transfer_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AccountResponse]:
    accounts = service.repository.list_accounts()
    paginated_accounts = accounts[offset : offset + limit]
    return [AccountResponse.model_validate(acc) for acc in paginated_accounts]