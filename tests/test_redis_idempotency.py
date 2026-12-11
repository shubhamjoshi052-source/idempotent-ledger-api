from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.ledger import IdempotencyStatus
from app.repositories.ledger_repo import InMemoryLedgerRepository
from app.schemas.transfer import Currency, TransferCreateRequest
from app.services.idempotency import (
    IdempotencyConflictError,
    IdempotencyCoordinator,
    IdempotencyInProgressError,
    RealRedisLock,
)
from app.services.transfer_service import TransferService


class FakeRedisClient:
    """Minimal in-memory Redis double supporting SET NX EX and compare-and-delete EVAL."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def set(self, name: str, value: str, nx: bool = False, ex: int | None = None) -> bool:
        del ex  # TTL is not simulated in this unit test double
        if nx and name in self.store:
            return False
        self.store[name] = value
        return True

    def eval(self, script: str, numkeys: int, *keys_and_args: str) -> int:
        del script, numkeys
        key, expected_token = keys_and_args[0], keys_and_args[1]
        if self.store.get(key) == expected_token:
            del self.store[key]
            return 1
        return 0


def test_real_redis_lock_acquires_blocks_duplicate_and_releases_only_with_matching_token() -> None:
    fake_redis = FakeRedisClient()
    lock = RealRedisLock(redis_client=fake_redis)

    token_1 = lock.acquire_lock("lock:idempotency:tx-100", ttl_seconds=10)
    assert token_1 is not None

    # Second caller cannot acquire while the lock is held.
    assert lock.acquire_lock("lock:idempotency:tx-100", ttl_seconds=10) is None

    # Wrong token must not release the lock.
    assert lock.release_lock("lock:idempotency:tx-100", "wrong-token") is False
    assert fake_redis.store["lock:idempotency:tx-100"] == token_1

    # Matching token releases the lock and allows re-acquisition.
    assert lock.release_lock("lock:idempotency:tx-100", token_1) is True
    assert "lock:idempotency:tx-100" not in fake_redis.store

    token_2 = lock.acquire_lock("lock:idempotency:tx-100", ttl_seconds=10)
    assert token_2 is not None
    assert token_2 != token_1


def test_coordinator_with_real_redis_lock_handles_retry_conflict_and_in_progress() -> None:
    repo = InMemoryLedgerRepository()
    fake_redis = FakeRedisClient()
    coordinator = IdempotencyCoordinator(
        repository=repo,
        lock_client=RealRedisLock(redis_client=fake_redis),
    )
    service = TransferService(repository=repo, idempotency=coordinator)

    sender = service.create_account("Aarav", Currency.INR, Decimal("500.00"))
    receiver = service.create_account("Meera", Currency.INR, Decimal("100.00"))

    request = TransferCreateRequest(
        from_account_id=sender.id,
        to_account_id=receiver.id,
        amount=Decimal("120.00"),
        currency=Currency.INR,
        description="Settlement",
    )

    # First execution completes and releases the Redis lock.
    first_res = service.execute_transfer_idempotent(request, idempotency_key="key-1")
    assert fake_redis.store == {}

    # Retry with identical payload replays the completed transfer without a second debit.
    retry_res = service.execute_transfer_idempotent(request, idempotency_key="key-1")
    assert retry_res.transfer_id == first_res.transfer_id
    assert repo.get_account(sender.id).balance == Decimal("380.00")  # type: ignore[union-attr]

    # Same key with a changed amount raises IdempotencyConflictError.
    modified_request = TransferCreateRequest(
        from_account_id=sender.id,
        to_account_id=receiver.id,
        amount=Decimal("200.00"),
        currency=Currency.INR,
        description="Settlement",
    )
    with pytest.raises(IdempotencyConflictError):
        service.execute_transfer_idempotent(modified_request, idempotency_key="key-1")

    # Simulate an active lock held by another worker for a new key.
    fake_redis.store["lock:idempotency:key-in-flight"] = str(uuid4())
    with pytest.raises(IdempotencyInProgressError):
        service.execute_transfer_idempotent(request, idempotency_key="key-in-flight")

    # Verify stored record status is COMPLETED for key-1.
    record = repo.get_idempotency_record("key-1")
    assert record is not None
    assert record.status == IdempotencyStatus.COMPLETED