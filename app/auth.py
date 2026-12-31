import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader

from .db import connect

api_key_header = APIKeyHeader(name="X-API-Key")


@dataclass(frozen=True)
class User:
    firm_id: str
    actor: str
    role: str


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(conn, firm_id: str, actor: str, role: str) -> str:
    key = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO api_keys (key_hash, firm_id, actor, role) VALUES (?, ?, ?, ?)",
        (hash_key(key), firm_id, actor, role),
    )
    return key


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def allow(*roles: str):
    def dependency(key: str = Depends(api_key_header), conn=Depends(get_conn)) -> User:
        row = conn.execute(
            "SELECT firm_id, actor, role FROM api_keys WHERE key_hash = ?",
            (hash_key(key),),
        ).fetchone()
        if not row:
            raise HTTPException(401, "invalid API key")
        if row["role"] not in roles:
            raise HTTPException(403, "not permitted for this role")
        return User(**dict(row))

    return dependency
