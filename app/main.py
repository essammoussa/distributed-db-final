"""Banking transfer REST API on CockroachDB.   Run: uvicorn app.main:app --port 8000"""
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from .db import bump, metrics, pool, run_transaction


class AppError(Exception):
    def __init__(self, status: int, msg: str):
        self.status, self.msg = status, msg


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="Distributed Bank (CockroachDB)", lifespan=lifespan)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")


class NewAccount(BaseModel):
    owner: str
    balance: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)


class Transfer(BaseModel):
    idempotency_key: UUID            # client generates ONE key per logical transfer and re-sends it on retries
    from_account: UUID
    to_account: UUID
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)


@app.post("/accounts", status_code=201)
def create_account(body: NewAccount):
    def txn(conn):
        row = conn.execute(
            "INSERT INTO accounts (owner, balance) VALUES (%s, %s) RETURNING id, owner, balance",
            (body.owner, body.balance),
        ).fetchone()
        return {"id": str(row[0]), "owner": row[1], "balance": str(row[2])}
    return run_transaction(txn)


@app.get("/accounts/{account_id}")
def get_account(account_id: UUID):
    def txn(conn):
        return conn.execute("SELECT id, owner, balance FROM accounts WHERE id = %s", (account_id,)).fetchone()
    row = run_transaction(txn)
    if not row:
        raise HTTPException(404, "account not found")
    return {"id": str(row[0]), "owner": row[1], "balance": str(row[2])}


@app.post("/transfer")
def transfer(body: Transfer):
    if body.from_account == body.to_account:
        raise HTTPException(400, "cannot transfer to the same account")
    bump("requests")

    def txn(conn):
        node = conn.execute("SELECT crdb_internal.node_id()").fetchone()[0]

        # Idempotency: if this key was already applied, return the stored result.
        old = conn.execute(
            "SELECT id, from_account, to_account, amount FROM transfers WHERE idempotency_key = %s",
            (body.idempotency_key,),
        ).fetchone()
        if old:
            bump("duplicate_requests")
            return {"transfer_id": str(old[0]), "amount": str(old[3]), "duplicate": True, "node": node}

        # Debit (the WHERE guard + CHECK constraint prevent overdraft)
        cur = conn.execute(
            "UPDATE accounts SET balance = balance - %s WHERE id = %s AND balance >= %s",
            (body.amount, body.from_account, body.amount),
        )
        if cur.rowcount == 0:
            exists = conn.execute("SELECT 1 FROM accounts WHERE id = %s", (body.from_account,)).fetchone()
            raise AppError(409, "insufficient funds") if exists else AppError(404, "source account not found")

        # Credit
        cur = conn.execute("UPDATE accounts SET balance = balance + %s WHERE id = %s", (body.amount, body.to_account))
        if cur.rowcount == 0:
            raise AppError(404, "destination account not found")   # exception => whole txn rolls back

        row = conn.execute(
            "INSERT INTO transfers (idempotency_key, from_account, to_account, amount) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (body.idempotency_key, body.from_account, body.to_account, body.amount),
        ).fetchone()
        return {"transfer_id": str(row[0]), "amount": str(body.amount), "duplicate": False, "node": node}

    try:
        return run_transaction(txn)
    except AppError as e:
        raise HTTPException(e.status, e.msg)
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@app.get("/stats")
def stats():
    """Invariant check: total money in the system must never change by transfers."""
    def txn(conn):
        return conn.execute("SELECT count(*), COALESCE(sum(balance), 0) FROM accounts").fetchone()
    n, total = run_transaction(txn)
    return {"accounts": n, "total_balance": str(total)}


@app.get("/health")
def health():
    def txn(conn):
        return conn.execute("SELECT crdb_internal.node_id()").fetchone()[0]
    return {"status": "ok", "served_by_node": run_transaction(txn)}


@app.get("/metrics")
def get_metrics():
    return metrics
