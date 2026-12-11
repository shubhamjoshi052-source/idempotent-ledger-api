from functools import lru_cache
import os

import redis

from app.db.session import create_session_factory
from app.repositories.pg_ledger_repo import PostgresLedgerRepository
from app.services.idempotency import (
    IdempotencyCoordinator,
    InMemoryRedisLock,
    RealRedisLock,
    RedisLockClient,
)
from app.services.transfer_service import TransferService

DEFAULT_SQLITE_URL = "sqlite:///./ledger.db"


@lru_cache
def get_repository() -> PostgresLedgerRepository:
    database_url = os.getenv("DATABASE_URL") or DEFAULT_SQLITE_URL
    session_factory = create_session_factory(database_url)
    repo = PostgresLedgerRepository(session_factory=session_factory)
    repo.create_tables()
    return repo


@lru_cache
def get_redis_client() -> redis.Redis | None:
    redis_url = os.getenv("REDIS_URL")
    if not redis_url:
        return None
    return redis.Redis.from_url(redis_url, decode_responses=True)


@lru_cache
def get_lock_client() -> RedisLockClient:
    redis_client = get_redis_client()
    if redis_client is not None:
        return RealRedisLock(redis_client=redis_client)
    return InMemoryRedisLock()


def get_idempotency_coordinator() -> IdempotencyCoordinator:
    return IdempotencyCoordinator(
        repository=get_repository(),
        lock_client=get_lock_client(),
    )


def get_transfer_service() -> TransferService:
    return TransferService(
        repository=get_repository(),
        idempotency=get_idempotency_coordinator(),
    )