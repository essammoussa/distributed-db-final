"""Connection pool + transaction runner with the 3 required resilience features:
  1. Retry on serialization failure (SQLSTATE 40001)
  2. Idempotent sends (handled in main.py with idempotency_key + UNIQUE constraint)
  3. Connection failover (pool + HAProxy; retry on connection errors with a fresh connection)
"""
import os
import random
import threading
import time

import psycopg
from psycopg_pool import ConnectionPool

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://root@localhost:26257/bank?sslmode=disable")
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "12"))

pool = ConnectionPool(
    DATABASE_URL,
    min_size=int(os.getenv("POOL_MIN", "6")),
    max_size=int(os.getenv("POOL_MAX", "30")),
    timeout=20,                 # max wait to get a connection
    max_lifetime=300,           # recycle connections so HAProxy re-balances them across nodes
    kwargs={"connect_timeout": 5},
    check=ConnectionPool.check_connection,  # drop dead connections before handing them out
    open=False,
)

# Simple counters shown at GET /metrics (useful evidence for the report)
metrics = {"requests": 0, "serialization_retries": 0, "connection_failovers": 0, "duplicate_requests": 0}
_lock = threading.Lock()


def bump(name: str, n: int = 1):
    with _lock:
        metrics[name] += n


def _sleep(attempt: int):
    # exponential backoff with jitter, capped at 1s
    time.sleep(min(0.05 * (2 ** attempt), 1.0) * random.uniform(0.5, 1.5))


def run_transaction(fn):
    """Run fn(conn) inside a transaction; commit on success, roll back on error.
    Retries on: serialization failures (40001/40003), unique-violation races
    (concurrent duplicate idempotency key), and connection errors (node down).
    """
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            with pool.connection() as conn:   # commits on exit, rolls back on exception
                return fn(conn)
        except psycopg.errors.UniqueViolation as e:   # two requests with same key raced; retry -> sees existing row
            last_err = e
        except psycopg.Error as e:
            sqlstate = getattr(e, "sqlstate", None) or ""
            if sqlstate.startswith("40"):             # 40001 retry txn, 40003 result unknown (safe: idempotent)
                last_err = e
                bump("serialization_retries")
            elif isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError)):  # node died / connection closed / pool timeout
                last_err = e
                bump("connection_failovers")
            else:
                raise
        _sleep(attempt)
    raise RuntimeError(f"transaction failed after {MAX_RETRIES} attempts: {last_err}")
