from collections import Counter
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.responses import JSONResponse

from . import ledger
from .auth import User, allow, get_conn
from .db import init_db
from .models import CLIENT_REF, BatchIn, ReversalIn


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Tenant Ledger", lifespan=lifespan)

writer = allow("writer")
reader = allow("writer", "reader")
anyone = allow("writer", "reader", "support")
ClientRef = Path(pattern=CLIENT_REF)
MAX_ID = 2**63 - 1


@app.exception_handler(ledger.NotFound)
def not_found(request: Request, exc: ledger.NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(ledger.Conflict)
def conflict(request: Request, exc: ledger.Conflict):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.post("/transactions/batch")
def import_batch(body: BatchIn, user: User = Depends(writer), conn=Depends(get_conn)):
    results = [{"row": i, **ledger.record(conn, user, raw)} for i, raw in enumerate(body.rows)]
    return {"summary": Counter(r["status"] for r in results), "results": results}


@app.post("/transactions/{transaction_id}/reverse", status_code=201)
def reverse_transaction(
    body: ReversalIn,
    transaction_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(writer),
    conn=Depends(get_conn),
):
    return ledger.reverse(conn, user, transaction_id, body.reason)


@app.get("/clients/{client_ref}/balance")
def get_balance(
    client_ref: str = ClientRef,
    as_of: date | None = None,
    known_at: datetime | None = None,
    user: User = Depends(anyone),
    conn=Depends(get_conn),
):
    as_of = as_of or datetime.now(timezone.utc).date()
    return ledger.balance(conn, user.firm_id, client_ref, as_of, known_at)


@app.get("/clients/{client_ref}/summary")
def get_summary(
    year: int = Query(ge=1970, le=9999),
    client_ref: str = ClientRef,
    user: User = Depends(reader),
    conn=Depends(get_conn),
):
    return ledger.monthly_summary(conn, user.firm_id, client_ref, year)


@app.get("/clients/{client_ref}/transactions")
def get_history(
    client_ref: str = ClientRef,
    after_id: int = Query(0, ge=0, le=MAX_ID),
    limit: int = Query(100, ge=1, le=1000),
    user: User = Depends(reader),
    conn=Depends(get_conn),
):
    return ledger.history(conn, user.firm_id, client_ref, after_id, limit)


@app.get("/audit")
def get_audit(
    after_id: int = Query(0, ge=0, le=MAX_ID),
    limit: int = Query(100, ge=1, le=1000),
    user: User = Depends(reader),
    conn=Depends(get_conn),
):
    return ledger.audit_trail(conn, user.firm_id, after_id, limit)
