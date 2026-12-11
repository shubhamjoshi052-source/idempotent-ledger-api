from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from app.models.ledger import Account, EntryDirection, LedgerEntry
from app.repositories.ledger_repo import InMemoryLedgerRepository
from app.schemas.transfer import Currency, TransferCreateRequest, TransferResponse
from app.services.idempotency import IdempotencyCoordinator


class LedgerDomainError(Exception):
    """Base error for business rule violations."""


class AccountNotFoundError(LedgerDomainError):
    """Raised when a referenced account does not exist."""


class CurrencyMismatchError(LedgerDomainError):
    """Raised when account currencies do not match the transfer."""


class InactiveAccountError(LedgerDomainError):
    """Raised when an account is inactive."""


class InsufficientFundsError(LedgerDomainError):
    """Raised when the sender balance is lower than the transfer amount."""


@dataclass
class TransferService:
    repository: InMemoryLedgerRepository
    idempotency: IdempotencyCoordinator | None = None

    def create_account(
        self,
        owner_name: str,
        currency: Currency,
        initial_balance: Decimal,
    ) -> Account:
        account = Account(
            owner_name=owner_name,
            currency=currency.value,
            balance=initial_balance,
        )
        return self.repository.save_account(account)

    def execute_transfer(
        self,
        request: TransferCreateRequest,
        idempotency_key: str,
    ) -> TransferResponse:
        sender = self.repository.get_account(request.from_account_id)
        if sender is None:
            raise AccountNotFoundError(f"Sender account {request.from_account_id} not found.")

        receiver = self.repository.get_account(request.to_account_id)
        if receiver is None:
            raise AccountNotFoundError(f"Receiver account {request.to_account_id} not found.")

        if not sender.is_active:
            raise InactiveAccountError(f"Sender account {sender.id} is inactive.")

        if not receiver.is_active:
            raise InactiveAccountError(f"Receiver account {receiver.id} is inactive.")

        target_currency = request.currency.value
        if sender.currency != target_currency or receiver.currency != target_currency:
            raise CurrencyMismatchError("All accounts and the transfer must use the same currency.")

        if not sender.can_debit(request.amount):
            raise InsufficientFundsError(f"Insufficient balance in account {sender.id}.")

        # Stage mutations on snapshots so a failure leaves original state untouched.
        staged_sender = Account(
            id=sender.id,
            owner_name=sender.owner_name,
            currency=sender.currency,
            balance=sender.balance,
            is_active=sender.is_active,
            created_at=sender.created_at,
        )
        staged_receiver = Account(
            id=receiver.id,
            owner_name=receiver.owner_name,
            currency=receiver.currency,
            balance=receiver.balance,
            is_active=receiver.is_active,
            created_at=receiver.created_at,
        )

        staged_sender.apply_entry(EntryDirection.DEBIT, request.amount)
        staged_receiver.apply_entry(EntryDirection.CREDIT, request.amount)

        transfer_id: UUID = uuid4()
        entries = [
            LedgerEntry(
                transfer_id=transfer_id,
                account_id=staged_sender.id,
                direction=EntryDirection.DEBIT,
                amount=request.amount,
            ),
            LedgerEntry(
                transfer_id=transfer_id,
                account_id=staged_receiver.id,
                direction=EntryDirection.CREDIT,
                amount=request.amount,
            ),
        ]

        self.repository.save_account(staged_sender)
        self.repository.save_account(staged_receiver)
        self.repository.append_entries(entries)

        return TransferResponse(
            transfer_id=transfer_id,
            idempotency_key=idempotency_key,
            from_account_id=staged_sender.id,
            to_account_id=staged_receiver.id,
            amount=request.amount,
            currency=request.currency,
            status="completed",
            created_at=datetime.now(UTC),
        )

    def execute_transfer_idempotent(
        self,
        request: TransferCreateRequest,
        idempotency_key: str,
    ) -> TransferResponse:
        if self.idempotency is None:
            return self.execute_transfer(request, idempotency_key)

        payload_for_hash = {
            "from_account_id": str(request.from_account_id),
            "to_account_id": str(request.to_account_id),
            "amount": str(request.amount),
            "currency": request.currency.value,
            "description": request.description,
        }

        lock_token, cached_record = self.idempotency.begin(idempotency_key, payload_for_hash)
        if cached_record is not None and cached_record.response_payload is not None:
            return TransferResponse.model_validate(cached_record.response_payload)

        try:
            response = self.execute_transfer(request, idempotency_key)
        except Exception:
            self.idempotency.fail(idempotency_key, lock_token)
            raise

        serialized = response.model_dump(mode="json")
        self.idempotency.complete(idempotency_key, response.transfer_id, serialized, lock_token)
        return response