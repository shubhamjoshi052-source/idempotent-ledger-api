from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

class EntryDirection(StrEnum):
    DEBIT = "debit"
    CREDIT = "credit"


class IdempotencyStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"

@dataclass
class Account:
    owner_name: str
    currency: str
    balance: Decimal = Decimal("0.00")
    is_active: bool = True
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def can_debit(self, amount: Decimal) -> bool:
        return self.is_active and self.balance >= amount

    def apply_entry(self, direction: EntryDirection, amount: Decimal) -> None:
        if not self.is_active:
            raise ValueError("Cannot apply ledger entry to an inactive account.")
        if amount <= Decimal("0.00"):
            raise ValueError("Ledger entry amount must be positive.")

        if direction == EntryDirection.DEBIT:
            if self.balance < amount:
                raise ValueError("Insufficient funds for debit.")
            self.balance -= amount
        elif direction == EntryDirection.CREDIT:
            self.balance += amount

@dataclass(frozen=True)
class LedgerEntry:
    transfer_id: UUID
    account_id: UUID
    direction: EntryDirection
    amount: Decimal
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

@dataclass
class IdempotencyRecord:
    key: str
    request_hash: str
    status: IdempotencyStatus = IdempotencyStatus.IN_PROGRESS
    transfer_id: UUID | None = None
    response_payload: dict | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))