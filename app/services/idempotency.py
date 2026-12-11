import hashlib
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from app.models.ledger import IdempotencyRecord, IdempotencyStatus
from app.repositories.ledger_repo import InMemoryLedgerRepository


class RedisLockClient(Protocol):
    def acquire_lock(self, lock_key: str, ttl_seconds: int = 10) -> str | None: ...
    def release_lock(self, lock_key: str, token: str) -> bool: ...


class InMemoryRedisLock:
    """Thread/process-local fallback lock for local development and unit tests."""

    def __init__(self) -> None:
        self._locks: dict[str, str] = {}

    def acquire_lock(self, lock_key: str, ttl_seconds: int = 10) -> str | None:
        if lock_key in self._locks:
            return None
        token = str(uuid4())
        self._locks[lock_key] = token
        return token

    def release_lock(self, lock_key: str, token: str) -> bool:
        if self._locks.get(lock_key) == token:
            del self._locks[lock_key]
            return True
        return False


class RealRedisLock:
    """Production Redis lock using atomic SET NX EX and compare-and-delete."""

    def __init__(self, redis_client: object) -> None:
        self._redis = redis_client

    def acquire_lock(self, lock_key: str, ttl_seconds: int = 10) -> str | None:
        token = str(uuid4())
        acquired = self._redis.set(lock_key, token, nx=True, ex=ttl_seconds)  # type: ignore[attr-defined]
        return token if acquired else None

    def release_lock(self, lock_key: str, token: str) -> bool:
        lua_script = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        result = self._redis.eval(lua_script, 1, lock_key, token)  # type: ignore[attr-defined]
        return bool(result)


class IdempotencyConflictError(Exception):
    """Raised when the same Idempotency-Key is reused with a different payload."""


class IdempotencyInProgressError(Exception):
    """Raised when an identical Idempotency-Key is currently being processed."""


def compute_request_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class IdempotencyCoordinator:
    repository: InMemoryLedgerRepository
    lock_client: RedisLockClient
    lock_ttl_seconds: int = 10

    def begin(self, key: str, payload: dict) -> tuple[str | None, IdempotencyRecord | None]:
        request_hash = compute_request_hash(payload)
        existing = self.repository.get_idempotency_record(key)

        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyConflictError("Idempotency-Key reused with a different request payload.")
            if existing.status == IdempotencyStatus.COMPLETED:
                return None, existing
            if existing.status == IdempotencyStatus.IN_PROGRESS:
                raise IdempotencyInProgressError("Request with this Idempotency-Key is already in progress.")

        lock_key = f"lock:idempotency:{key}"
        token = self.lock_client.acquire_lock(lock_key, ttl_seconds=self.lock_ttl_seconds)
        if token is None:
            raise IdempotencyInProgressError("Concurrent request holds the idempotency lock.")

        # Re-check record after acquiring lock in case a previous worker just finished.
        existing_after_lock = self.repository.get_idempotency_record(key)
        if existing_after_lock is not None:
            self.lock_client.release_lock(lock_key, token)
            if existing_after_lock.request_hash != request_hash:
                raise IdempotencyConflictError("Idempotency-Key reused with a different request payload.")
            if existing_after_lock.status == IdempotencyStatus.COMPLETED:
                return None, existing_after_lock
            raise IdempotencyInProgressError("Request with this Idempotency-Key is already in progress.")

        record = IdempotencyRecord(
            key=key,
            request_hash=request_hash,
            status=IdempotencyStatus.IN_PROGRESS,
        )
        self.repository.save_idempotency_record(record)
        return token, None

    def complete(self, key: str, transfer_id: object, response_payload: dict, lock_token: str | None) -> None:
        record = self.repository.get_idempotency_record(key)
        if record is not None:
            record.status = IdempotencyStatus.COMPLETED
            record.transfer_id = transfer_id  # type: ignore[assignment]
            record.response_payload = response_payload
            self.repository.save_idempotency_record(record)
        if lock_token:
            self.lock_client.release_lock(f"lock:idempotency:{key}", lock_token)

    def fail(self, key: str, lock_token: str | None) -> None:
        record = self.repository.get_idempotency_record(key)
        if record is not None:
            record.status = IdempotencyStatus.FAILED
            self.repository.save_idempotency_record(record)
        if lock_token:
            self.lock_client.release_lock(f"lock:idempotency:{key}", lock_token)