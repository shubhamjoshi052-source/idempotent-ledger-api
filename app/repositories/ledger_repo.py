from copy import deepcopy
from uuid import UUID

from app.models.ledger import Account, IdempotencyRecord, LedgerEntry


class InMemoryLedgerRepository:
    def __init__(self) -> None:
        self._accounts: dict[UUID, Account] = {}
        self._entries: list[LedgerEntry] = []
        self._idempotency: dict[str, IdempotencyRecord] = {}

    def save_account(self, account: Account) -> Account:
        self._accounts[account.id] = account
        return account

    def get_account(self, account_id: UUID) -> Account | None:
        return self._accounts.get(account_id)

    def list_accounts(self) -> list[Account]:
        return list(self._accounts.values())

    def append_entries(self, entries: list[LedgerEntry]) -> None:
        self._entries.extend(entries)

    def get_entries_for_account(self, account_id: UUID) -> list[LedgerEntry]:
        return [entry for entry in self._entries if entry.account_id == account_id]

    def get_idempotency_record(self, key: str) -> IdempotencyRecord | None:
        record = self._idempotency.get(key)
        return deepcopy(record) if record else None

    def list_accounts(self) -> list[Account]:
        return list(self._accounts.values())

    def save_idempotency_record(self, record: IdempotencyRecord) -> IdempotencyRecord:
        self._idempotency[record.key] = deepcopy(record)
        return deepcopy(record)