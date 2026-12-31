import json
import sqlite3
from datetime import date, datetime, timezone

from pydantic import ValidationError

from .db import write_tx
from .models import TransactionIn, to_decimal


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def timestamp(moment: datetime | None = None) -> str:
    moment = moment or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


def audit(conn, user, action, transaction_id=None, detail=None):
    conn.execute(
        "INSERT INTO audit_log (firm_id, actor, action, transaction_id, detail, at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (user.firm_id, user.actor, action, transaction_id, json.dumps(detail), timestamp()),
    )


def present(row: sqlite3.Row) -> dict:
    item = dict(row)
    del item["firm_id"]
    item["amount"] = to_decimal(item.pop("amount_minor"), item["currency"])
    return item


def record(conn, user, raw) -> dict:
    try:
        tx = TransactionIn.model_validate(raw)
    except ValidationError as exc:
        errors = [
            {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
            for e in exc.errors()
        ]
        with write_tx(conn):
            audit(conn, user, "rejected", detail=errors)
        return {"status": "rejected", "errors": errors}

    values = (
        tx.client_ref,
        tx.type,
        tx.signed_minor,
        tx.currency,
        tx.effective_date.isoformat(),
    )
    with write_tx(conn):
        existing = conn.execute(
            "SELECT id, client_ref, type, amount_minor, currency, effective_date"
            " FROM transactions WHERE firm_id = ? AND external_id = ?",
            (user.firm_id, tx.external_id),
        ).fetchone()
        if existing:
            status = "duplicate" if tuple(existing)[1:] == values else "conflict"
            audit(conn, user, status, existing["id"], tx.model_dump(mode="json"))
            return {"status": status, "id": existing["id"]}

        similar = conn.execute(
            "SELECT t.id FROM transactions t WHERE t.firm_id = ? AND t.client_ref = ?"
            " AND t.type = ? AND t.amount_minor = ? AND t.currency = ?"
            " AND t.effective_date = ? AND t.reverses_id IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM transactions r"
            " WHERE r.firm_id = t.firm_id AND r.reverses_id = t.id)",
            (user.firm_id, *values),
        ).fetchall()
        new_id = conn.execute(
            "INSERT INTO transactions (firm_id, client_ref, type, amount_minor, currency,"
            " effective_date, external_id, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user.firm_id, *values, tx.external_id, user.actor, timestamp()),
        ).lastrowid
        similar_ids = [r["id"] for r in similar]
        audit(conn, user, "created", new_id, {"possible_duplicate_of": similar_ids})

    return {"status": "created", "id": new_id, "possible_duplicate_of": similar_ids}


def reverse(conn, user, transaction_id: int, reason: str) -> dict:
    with write_tx(conn):
        original = conn.execute(
            "SELECT * FROM transactions WHERE firm_id = ? AND id = ?",
            (user.firm_id, transaction_id),
        ).fetchone()
        if not original:
            raise NotFound("transaction not found")
        if original["reverses_id"] is not None:
            raise Conflict("a reversal cannot be reversed")
        try:
            new_id = conn.execute(
                "INSERT INTO transactions (firm_id, client_ref, type, amount_minor, currency,"
                " effective_date, reverses_id, reason, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user.firm_id,
                    original["client_ref"],
                    original["type"],
                    -original["amount_minor"],
                    original["currency"],
                    original["effective_date"],
                    transaction_id,
                    reason,
                    user.actor,
                    timestamp(),
                ),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise Conflict("transaction is already reversed")
        audit(conn, user, "reversed", transaction_id, {"reversal_id": new_id, "reason": reason})
    return {"id": new_id, "reverses_id": transaction_id}


def require_client(conn, firm_id: str, client_ref: str) -> None:
    found = conn.execute(
        "SELECT 1 FROM transactions WHERE firm_id = ? AND client_ref = ? LIMIT 1",
        (firm_id, client_ref),
    ).fetchone()
    if not found:
        raise NotFound("client not found")


def balance(conn, firm_id, client_ref, as_of: date, known_at: datetime | None) -> dict:
    require_client(conn, firm_id, client_ref)
    rows = conn.execute(
        "SELECT currency, SUM(amount_minor) AS total FROM transactions"
        " WHERE firm_id = ? AND client_ref = ? AND effective_date <= ? AND created_at <= ?"
        " GROUP BY currency",
        (firm_id, client_ref, as_of.isoformat(), timestamp(known_at)),
    ).fetchall()
    return {
        "client_ref": client_ref,
        "as_of": as_of.isoformat(),
        "balances": {r["currency"]: to_decimal(r["total"], r["currency"]) for r in rows},
    }


def monthly_summary(conn, firm_id, client_ref, year: int) -> list[dict]:
    require_client(conn, firm_id, client_ref)
    rows = conn.execute(
        "SELECT substr(effective_date, 1, 7) AS month, currency,"
        " SUM(CASE WHEN type IN ('deposit', 'transfer_in') THEN amount_minor ELSE 0 END) AS inflows,"
        " -SUM(CASE WHEN type IN ('withdrawal', 'transfer_out') THEN amount_minor ELSE 0 END) AS outflows,"
        " -SUM(CASE WHEN type = 'fee' THEN amount_minor ELSE 0 END) AS fees,"
        " SUM(amount_minor) AS net_change"
        " FROM transactions WHERE firm_id = ? AND client_ref = ?"
        " AND effective_date BETWEEN ? AND ?"
        " GROUP BY month, currency ORDER BY month, currency",
        (firm_id, client_ref, f"{year:04d}-01-01", f"{year:04d}-12-31"),
    ).fetchall()
    return [
        {
            "month": r["month"],
            "currency": r["currency"],
            **{
                key: to_decimal(r[key], r["currency"])
                for key in ("inflows", "outflows", "fees", "net_change")
            },
        }
        for r in rows
    ]


def history(conn, firm_id, client_ref, after_id: int, limit: int) -> list[dict]:
    require_client(conn, firm_id, client_ref)
    rows = conn.execute(
        "SELECT * FROM transactions WHERE firm_id = ? AND client_ref = ? AND id > ?"
        " ORDER BY id LIMIT ?",
        (firm_id, client_ref, after_id, limit),
    ).fetchall()
    return [present(r) for r in rows]


def audit_trail(conn, firm_id, after_id: int, limit: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, actor, action, transaction_id, detail, at FROM audit_log"
        " WHERE firm_id = ? AND id > ? ORDER BY id LIMIT ?",
        (firm_id, after_id, limit),
    ).fetchall()
    return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
