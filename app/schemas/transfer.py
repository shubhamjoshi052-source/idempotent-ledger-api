from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class Currency(StrEnum):
    INR = "INR"
    USD = "USD"


class AccountCreateRequest(BaseModel):
    owner_name: str = Field(..., min_length=2, max_length=120)
    currency: Currency = Currency.INR
    initial_balance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), max_digits=14, decimal_places=2)


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_name: str
    currency: Currency
    balance: Decimal
    is_active: bool
    created_at: datetime


class TransferCreateRequest(BaseModel):
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"), max_digits=14, decimal_places=2)
    currency: Currency = Currency.INR
    description: str | None = Field(default=None, max_length=255)

    @field_validator("amount")
    @classmethod
    def validate_amount_precision(cls, value: Decimal) -> Decimal:
        if value.as_tuple().exponent < -2:
            raise ValueError("Amount cannot have more than 2 decimal places.")
        return value

    @model_validator(mode="after")
    def validate_distinct_accounts(self) -> "TransferCreateRequest":
        if self.from_account_id == self.to_account_id:
            raise ValueError("from_account_id and to_account_id must be different.")
        return self


class TransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transfer_id: UUID
    idempotency_key: str
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal
    currency: Currency
    status: str
    created_at: datetime