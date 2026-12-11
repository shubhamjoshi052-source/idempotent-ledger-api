from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api.deps import get_lock_client, get_redis_client, get_repository
from app.main import app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_ledger.db"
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


def test_account_persists_across_client_recreation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "persist_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.delenv("REDIS_URL", raising=False)
    get_repository.cache_clear()

    with TestClient(app) as first_client:
        create_res = first_client.post(
            "/accounts",
            json={"owner_name": "Aarav Sharma", "currency": "INR", "initial_balance": "1000.00"},
        )
        assert create_res.status_code == 201
        account_id = create_res.json()["id"]

    # Simulate a fresh app/client instance reading from the same SQLite database
    get_repository.cache_clear()
    with TestClient(app) as second_client:
        get_res = second_client.get(f"/accounts/{account_id}")
        assert get_res.status_code == 200
        data = get_res.json()
        assert data["owner_name"] == "Aarav Sharma"
        assert float(data["balance"]) == 1000.00


def test_transfer_updates_balances_and_enforces_idempotency(client: TestClient) -> None:
    acc1 = client.post(
        "/accounts",
        json={"owner_name": "Sender", "currency": "INR", "initial_balance": "1000.00"},
    ).json()
    acc2 = client.post(
        "/accounts",
        json={"owner_name": "Receiver", "currency": "INR", "initial_balance": "200.00"},
    ).json()

    headers = {"Idempotency-Key": "idem-test-001"}
    payload = {
        "from_account_id": acc1["id"],
        "to_account_id": acc2["id"],
        "amount": "250.00",
        "currency": "INR",
        "description": "Test transfer",
    }

    # 1. Initial transfer
    first_tx = client.post("/transfers", json=payload, headers=headers)
    assert first_tx.status_code == 201
    first_body = first_tx.json()

    assert float(client.get(f"/accounts/{acc1['id']}").json()["balance"]) == 750.00
    assert float(client.get(f"/accounts/{acc2['id']}").json()["balance"]) == 450.00

    entries_acc1 = client.get(f"/accounts/{acc1['id']}/entries").json()
    entries_acc2 = client.get(f"/accounts/{acc2['id']}/entries").json()
    assert any(e["direction"] == "debit" and float(e["amount"]) == 250.00 for e in entries_acc1)
    assert any(e["direction"] == "credit" and float(e["amount"]) == 250.00 for e in entries_acc2)

    # 2. Replay exact same key + payload -> should not deduct again
    replay_tx = client.post("/transfers", json=payload, headers=headers)
    assert replay_tx.status_code in (200, 201)
    assert float(client.get(f"/accounts/{acc1['id']}").json()["balance"]) == 750.00
    assert float(client.get(f"/accounts/{acc2['id']}").json()["balance"]) == 450.00
    if "transfer_id" in first_body and "transfer_id" in replay_tx.json():
        assert replay_tx.json()["transfer_id"] == first_body["transfer_id"]

    # 3. Same key + altered payload -> 409 conflict
    conflict_payload = {**payload, "amount": "260.00"}
    conflict_tx = client.post("/transfers", json=conflict_payload, headers=headers)
    assert conflict_tx.status_code == 409


def test_entries_pagination(client: TestClient) -> None:
    acc1 = client.post(
        "/accounts",
        json={"owner_name": "Payer", "currency": "INR", "initial_balance": "1000.00"},
    ).json()
    acc2 = client.post(
        "/accounts",
        json={"owner_name": "Payee", "currency": "INR", "initial_balance": "0.00"},
    ).json()

    for idx in range(3):
        res = client.post(
            "/transfers",
            json={
                "from_account_id": acc1["id"],
                "to_account_id": acc2["id"],
                "amount": "10.00",
                "currency": "INR",
                "description": f"Transfer {idx + 1}",
            },
            headers={"Idempotency-Key": f"idem-page-{idx}"},
        )
        assert res.status_code == 201

    page_1 = client.get(f"/accounts/{acc1['id']}/entries?limit=2&offset=0").json()
    page_2 = client.get(f"/accounts/{acc1['id']}/entries?limit=2&offset=2").json()

    assert len(page_1) == 2
    assert len(page_2) == 1
    assert page_1[0]["id"] != page_2[0]["id"]


def test_entries_direction_filter(client: TestClient) -> None:
    main_acc = client.post(
        "/accounts",
        json={"owner_name": "Main Account", "currency": "INR", "initial_balance": "1000.00"},
    ).json()
    other_acc = client.post(
        "/accounts",
        json={"owner_name": "Counterparty", "currency": "INR", "initial_balance": "500.00"},
    ).json()

    # Outgoing transfer -> debit on main_acc
    out_res = client.post(
        "/transfers",
        json={
            "from_account_id": main_acc["id"],
            "to_account_id": other_acc["id"],
            "amount": "200.00",
            "currency": "INR",
            "description": "Outgoing payment",
        },
        headers={"Idempotency-Key": "idem-dir-out-001"},
    )
    assert out_res.status_code == 201

    # Incoming transfer -> credit on main_acc
    in_res = client.post(
        "/transfers",
        json={
            "from_account_id": other_acc["id"],
            "to_account_id": main_acc["id"],
            "amount": "50.00",
            "currency": "INR",
            "description": "Incoming refund",
        },
        headers={"Idempotency-Key": "idem-dir-in-002"},
    )
    assert in_res.status_code == 201

    all_entries = client.get(f"/accounts/{main_acc['id']}/entries").json()
    debit_entries = client.get(f"/accounts/{main_acc['id']}/entries?direction=debit").json()
    credit_entries = client.get(f"/accounts/{main_acc['id']}/entries?direction=credit").json()

    assert len(all_entries) == 2
    assert len(debit_entries) == 1
    assert len(credit_entries) == 1
    assert debit_entries[0]["direction"] == "debit"
    assert float(debit_entries[0]["amount"]) == 200.00
    assert credit_entries[0]["direction"] == "credit"
    assert float(credit_entries[0]["amount"]) == 50.00