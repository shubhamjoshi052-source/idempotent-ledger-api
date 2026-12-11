from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AccountRow, IdempotencyRecordRow, LedgerEntryRow
from app.db.session import Base
from app.models.ledger import (
    Account,
    EntryDirection,
    IdempotencyRecord,
    IdempotencyStatus,
    LedgerEntry,
)


class PostgresLedgerRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_tables(self) -> None:
        engine = self._session_factory.kw["bind"]
        Base.metadata.create_all(bind=engine)

    def save_account(self, account: Account) -> Account:
        with self._session_factory() as session, session.begin():
            row = session.get(AccountRow, account.id)
            if row is None:
                row = AccountRow(
                    id=account.id,
                    owner_name=account.owner_name,
                    currency=account.currency,
                    balance=account.balance,
                    is_active=account.is_active,
                    created_at=account.created_at,
                )
                session.add(row)
            else:
                row.owner_name = account.owner_name
                row.currency = account.currency
                row.balance = account.balance
                row.is_active = account.is_active
        return account

    def get_account(self, account_id: UUID) -> Account | None:
        with self._session_factory() as session:
            row = session.get(AccountRow, account_id)
            if row is None:
                return None
            return self._to_account(row)

    def append_entries(self, entries: Iterable[LedgerEntry]) -> None:
        with self._session_factory() as session, session.begin():
            for entry in entries:
                session.add(
                    LedgerEntryRow(
                        id=entry.id,
                        transfer_id=entry.transfer_id,
                        account_id=entry.account_id,
                        direction=entry.direction.value,
                        amount=entry.amount,
                        created_at=entry.created_at,
                    )
                )

    def get_entries_for_account(self, account_id: UUID) -> list[LedgerEntry]:
        with self._session_factory() as session:
            stmt = (
                select(LedgerEntryRow)
                .where(LedgerEntryRow.account_id == account_id)
                .order_by(LedgerEntryRow.created_at.asc())
            )
            rows = session.scalars(stmt).all()
            return [self._to_entry(row) for row in rows]

    def get_idempotency_record(self, key: str) -> IdempotencyRecord | None:
        with self._session_factory() as session:
            row = session.get(IdempotencyRecordRow, key)
            if row is None:
                return None
            return self._to_idempotency_record(row)

    def save_idempotency_record(self, record: IdempotencyRecord) -> None:
        with self._session_factory() as session, session.begin():
            row = session.get(IdempotencyRecordRow, record.key)
            if row is None:
                row = IdempotencyRecordRow(
                    key=record.key,
                    request_hash=record.request_hash,
                    status=record.status.value,
                    transfer_id=record.transfer_id,
                    response_payload=record.response_payload,
                )
                session.add(row)
            else:
                row.request_hash = record.request_hash
                row.status = record.status.value
                row.transfer_id = record.transfer_id
                row.response_payload = record.response_payload

    @staticmethod
    def _to_account(row: AccountRow) -> Account:
        return Account(
            id=row.id,
            owner_name=row.owner_name,
            currency=row.currency,
            balance=row.balance,
            is_active=row.is_active,
            created_at=row.created_at,
        )

    @staticmethod
    def _to_entry(row: LedgerEntryRow) -> LedgerEntry:
        return LedgerEntry(
            id=row.id,
            transfer_id=row.transfer_id,
            account_id=row.account_id,
            direction=EntryDirection(row.direction),
            amount=row.amount,
            created_at=row.created_at,
        )

    @staticmethod
    def _to_idempotency_record(row: IdempotencyRecordRow) -> IdempotencyRecord:
        return IdempotencyRecord(
            key=row.key,
            request_hash=row.request_hash,
            status=IdempotencyStatus(row.status),
            transfer_id=row.transfer_id,
            response_payload=row.response_payload,
        )

    def list_accounts(self) -> list[Account]:
        with self._session_factory() as session:
            stmt = select(AccountRow).order_by(AccountRow.created_at.asc())
            rows = session.scalars(stmt).all()
            return [self._to_account(row) for row in rows]
    