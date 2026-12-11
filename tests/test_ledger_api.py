from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.deps import get_lock_client, get_redis_client, get_repository
from app.main import app
from app.models.ledger import EntryDirection


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide a TestClient backed by an isolated SQLite database per test."""
    db_file = tmp_path / "ledger_api_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.delenv("REDIS_URL", raising=False)

    get_repository.cache_clear()
    get_redis_client.cache_clear()
    get_lock_client.cache_clear()

    with TestClient(app) as test_client:
        yield test_client

    get_repository.cache_clear()
    get_redis_client.cache_clear()
    get_lock_client.cache_clear()


def _create_account(
    client: TestClient, owner_name: str, initial_balance: str, currency: str = "INR"
) -> dict:
    response = client.post(
        "/accounts",
        json={
            "owner_name": owner_name,
            "currency": currency,
            "initial_balance": initial_balance,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_double_entry_transfer_updates_balances_and_ledger_entries(client: TestClient) -> None:
    sender = _create_account(client, "Aarav Sharma", "1000.00")
    receiver = _create_account(client, "Meera Nair", "250.00")

    transfer_payload = {
        "from_account_id": sender["id"],
        "to_account_id": receiver["id"],
        "amount": "300.00",
        "currency": "INR",
        "description": "Invoice settlement",
    }
    response = client.post(
        "/transfers",
        json=transfer_payload,
        headers={"Idempotency-Key": "idem-double-entry-001"},
    )
    assert response.status_code == 201
    transfer_data = response.json()
    assert transfer_data["status"] == "completed"
    assert Decimal(transfer_data["amount"]) == Decimal("300.00")

    sender_after = client.get(f"/accounts/{sender['id']}").json()
    receiver_after = client.get(f"/accounts/{receiver['id']}").json()
    assert Decimal(sender_after["balance"]) == Decimal("700.00")
    assert Decimal(receiver_after["balance"]) == Decimal("550.00")

    # Verify balanced DEBIT and CREDIT entries in the repository.
    repo = get_repository()
    sender_entries = repo.get_entries_for_account(UUID(sender_after["id"]))
    receiver_entries = repo.get_entries_for_account(UUID(receiver_after["id"]))

    assert len(sender_entries) == 1
    assert sender_entries[0].direction == EntryDirection.DEBIT
    assert sender_entries[0].amount == Decimal("300.00")

    assert len(receiver_entries) == 1
    assert receiver_entries[0].direction == EntryDirection.CREDIT
    assert receiver_entries[0].amount == Decimal("300.00")
    assert sender_entries[0].transfer_id == receiver_entries[0].transfer_id


def test_idempotent_retry_returns_same_transfer_without_double_debit(client: TestClient) -> None:
    sender = _create_account(client, "Rohan Verma", "500.00")
    receiver = _create_account(client, "Kavya Iyer", "100.00")
    idempotency_key = "idem-retry-same-payload-002"

    payload = {
        "from_account_id": sender["id"],
        "to_account_id": receiver["id"],
        "amount": "150.00",
        "currency": "INR",
    }
    headers = {"Idempotency-Key": idempotency_key}

    first_response = client.post("/transfers", json=payload, headers=headers)
    retry_response = client.post("/transfers", json=payload, headers=headers)

    assert first_response.status_code == 201
    assert retry_response.status_code == 201
    assert first_response.json()["transfer_id"] == retry_response.json()["transfer_id"]

    # Balance should only reflect a single 150.00 debit, not 300.00.
    sender_after = client.get(f"/accounts/{sender['id']}").json()
    receiver_after = client.get(f"/accounts/{receiver['id']}").json()
    assert Decimal(sender_after["balance"]) == Decimal("350.00")
    assert Decimal(receiver_after["balance"]) == Decimal("250.00")


def test_same_idempotency_key_with_different_payload_returns_conflict(client: TestClient) -> None:
    sender = _create_account(client, "Vikram Rao", "800.00")
    receiver = _create_account(client, "Ananya Das", "200.00")
    shared_key = "idem-conflict-key-003"

    first_payload = {
        "from_account_id": sender["id"],
        "to_account_id": receiver["id"],
        "amount": "100.00",
        "currency": "INR",
    }
    modified_payload = {
        "from_account_id": sender["id"],
        "to_account_id": receiver["id"],
        "amount": "250.00",
        "currency": "INR",
    }

    first_res = client.post(
        "/transfers",
        json=first_payload,
        headers={"Idempotency-Key": shared_key},
    )
    conflict_res = client.post(
        "/transfers",
        json=modified_payload,
        headers={"Idempotency-Key": shared_key},
    )

    assert first_res.status_code == 201
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error"] == "idempotency_conflict"

    # Conflicting request must not mutate balances.
    sender_after = client.get(f"/accounts/{sender['id']}").json()
    assert Decimal(sender_after["balance"]) == Decimal("700.00")


def test_insufficient_funds_rejects_transfer_and_leaves_balances_unchanged(
    client: TestClient,
) -> None:
    sender = _create_account(client, "Low Balance User", "50.00")
    receiver = _create_account(client, "Recipient User", "100.00")

    response = client.post(
        "/transfers",
        json={
            "from_account_id": sender["id"],
            "to_account_id": receiver["id"],
            "amount": "75.00",
            "currency": "INR",
        },
        headers={"Idempotency-Key": f"idem-insufficient-{uuid4()}"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "insufficient_funds"

    sender_after = client.get(f"/accounts/{sender['id']}").json()
    receiver_after = client.get(f"/accounts/{receiver['id']}").json()
    assert Decimal(sender_after["balance"]) == Decimal("50.00")
    assert Decimal(receiver_after["balance"]) == Decimal("100.00")