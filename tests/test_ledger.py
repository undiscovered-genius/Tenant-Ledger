import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.db import connect


def row(**overrides):
    return {
        "external_id": "ext-1",
        "client_ref": "C001",
        "type": "deposit",
        "amount": "100.10",
        "currency": "USD",
        "effective_date": "2026-03-15",
        **overrides,
    }


def send(client, headers, *rows):
    response = client.post("/transactions/batch", json={"rows": list(rows)}, headers=headers)
    assert response.status_code == 200
    return response.json()["results"]


def balances(client, headers, **params):
    response = client.get("/clients/C001/balance", params=params, headers=headers)
    return response.json()["balances"]


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": "-5"},
        {"amount": "0"},
        {"amount": 10.5},
        {"amount": "1.001"},
        {"amount": "1.5", "currency": "JPY"},
        {"currency": "XXX"},
        {"effective_date": "2999-01-01"},
        {"client_ref": "John Smith"},
        {"client_ref": None},
        {"firm_id": "firm-b"},
    ],
)
def test_bad_row_is_rejected_without_blocking_the_batch(client, keys, bad):
    results = send(client, keys["a"], row(external_id="bad", **bad), row())
    assert [r["status"] for r in results] == ["rejected", "created"]
    assert balances(client, keys["a"]) == {"USD": "100.10"}


def test_resend_is_safe_and_changed_resend_is_a_conflict(client, keys):
    send(client, keys["a"], row())
    assert send(client, keys["a"], row())[0]["status"] == "duplicate"
    assert send(client, keys["a"], row(amount="999"))[0]["status"] == "conflict"
    assert balances(client, keys["a"]) == {"USD": "100.10"}


def test_same_details_under_a_new_id_are_flagged(client, keys):
    first, second = send(client, keys["a"], row(), row(external_id="ext-2"))
    assert second["possible_duplicate_of"] == [first["id"]]


def test_money_is_exact_and_currencies_stay_separate(client, keys):
    send(
        client,
        keys["a"],
        row(external_id="1", amount="0.10"),
        row(external_id="2", amount="0.20"),
        row(external_id="3", amount="500", currency="JPY"),
    )
    assert balances(client, keys["a"]) == {"USD": "0.30", "JPY": "500"}


def test_firms_cannot_see_or_touch_each_other(client, keys):
    tx_id = send(client, keys["a"], row())[0]["id"]
    for path in ("balance", "transactions", "summary?year=2026"):
        assert client.get(f"/clients/C001/{path}", headers=keys["b"]).status_code == 404
    response = client.post(
        f"/transactions/{tx_id}/reverse", json={"reason": "not mine"}, headers=keys["b"]
    )
    assert response.status_code == 404
    assert client.get("/audit", headers=keys["b"]).json() == []
    assert send(client, keys["b"], row(amount="7"))[0]["status"] == "created"
    assert balances(client, keys["a"]) == {"USD": "100.10"}


def test_support_sees_balance_only(client, keys):
    send(client, keys["a"], row())
    assert balances(client, keys["support"]) == {"USD": "100.10"}
    assert client.get("/clients/C001/transactions", headers=keys["support"]).status_code == 403
    assert client.get("/audit", headers=keys["support"]).status_code == 403
    response = client.post("/transactions/batch", json={"rows": [row()]}, headers=keys["support"])
    assert response.status_code == 403
    assert client.get("/audit", headers={"X-API-Key": "nope"}).status_code == 401


def test_reversal_corrects_the_balance_and_keeps_history(client, keys):
    tx_id = send(client, keys["a"], row())[0]["id"]
    before = client.get("/clients/C001/transactions", headers=keys["a"]).json()[0]["created_at"]
    url = f"/transactions/{tx_id}/reverse"
    reversal = client.post(url, json={"reason": "keyed twice"}, headers=keys["a"])
    assert reversal.status_code == 201
    assert client.post(url, json={"reason": "again"}, headers=keys["a"]).status_code == 409
    assert balances(client, keys["a"]) == {"USD": "0.00"}
    assert balances(client, keys["a"], known_at=before) == {"USD": "100.10"}
    history = client.get("/clients/C001/transactions", headers=keys["a"]).json()
    assert [t["amount"] for t in history] == ["100.10", "-100.10"]
    assert history[1]["created_by"] == "a"


def test_as_of_balance_and_monthly_summary(client, keys):
    send(
        client,
        keys["a"],
        row(external_id="1", amount="100", effective_date="2026-03-31"),
        row(external_id="2", amount="30", type="withdrawal", effective_date="2026-04-01"),
        row(external_id="3", amount="5", type="fee", effective_date="2026-04-30"),
    )
    assert balances(client, keys["a"], as_of="2026-03-31") == {"USD": "100.00"}
    summary = client.get("/clients/C001/summary?year=2026", headers=keys["a"]).json()
    assert summary[1] == {
        "month": "2026-04",
        "currency": "USD",
        "inflows": "0.00",
        "outflows": "30.00",
        "fees": "5.00",
        "net_change": "-35.00",
    }


def test_concurrent_resends_create_one_transaction(client, keys):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: send(client, keys["a"], row())[0], range(24)))
    assert [r["status"] for r in results].count("created") == 1
    assert balances(client, keys["a"]) == {"USD": "100.10"}


def test_concurrent_reversals_apply_once(client, keys):
    tx_id = send(client, keys["a"], row())[0]["id"]

    def attempt(_):
        url = f"/transactions/{tx_id}/reverse"
        return client.post(url, json={"reason": "error"}, headers=keys["a"]).status_code

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(attempt, range(16)))
    assert codes.count(201) == 1 and codes.count(409) == 15


@pytest.mark.parametrize("statement", ["DELETE FROM transactions", "UPDATE transactions SET amount_minor = 1"])
def test_database_refuses_to_rewrite_history(client, keys, statement):
    send(client, keys["a"], row())
    conn = connect()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(statement)
    conn.close()
