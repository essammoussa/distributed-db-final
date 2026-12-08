# Distributed Banking Transfer System (CockroachDB v23.1)

Distributed Database Systems – Fall 2026 – Alexandria University.
REST API (FastAPI + psycopg3) on a **3-node CockroachDB cluster** behind **HAProxy**.

```
Client/Locust -> FastAPI (pool) -> HAProxy :26257 -> roach1 | roach2 | roach3   (Raft, 3 replicas)
```

## Quick start
Run all commands from the repository root (`cd distributed-bank`):
```bash
docker compose up -d                 # starts 3 nodes + HAProxy + init job (returns before init completes)
docker logs -f crdb-init             # wait until it exits with "Cluster initialised and schema created."
docker exec roach1 cockroach node status --insecure   # verify all 3 nodes are live (port 26357 is RPC; CLI uses 26257)
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000     # API docs: http://localhost:8000/docs
python scripts/seed.py 100 1000      # 100 accounts x 1000 -> accounts.json
```
To stop and reset cluster state/volumes cleanly: `docker compose down -v`.
UIs: DB Console http://localhost:8080 | HAProxy stats http://localhost:8404

## API
| Method | Path | Purpose |
|---|---|---|
| POST | `/accounts` | create account `{owner, balance}` |
| GET | `/accounts/{id}` | read balance |
| POST | `/transfer` | `{idempotency_key, from_account, to_account, amount}` |
| GET | `/stats` | account count + total money (invariant check) |
| GET | `/health` | which DB node served the request |
| GET | `/metrics` | retry / failover / duplicate counters |

## Fault-tolerance features
| Requirement | Implementation (`app/db.py`, `app/main.py`) |
|---|---|
| Retry on serialization failure | `run_transaction` retries SQLSTATE `40001`/`40003` with exponential backoff + jitter |
| Idempotent sends | client-supplied `idempotency_key` with `UNIQUE` constraint; replay returns the stored result; racing duplicates hit `UniqueViolation` -> retry -> see existing row |
| Connection failover | `psycopg_pool` through HAProxy (health checks on `/health?ready=1`); on `OperationalError` / `InterfaceError` the broken connection is discarded and the txn retried on a new connection to a live node |

## Tests
```bash
# 1) concurrent inserts + hot-account contention + duplicate keys + money-conservation check
python scripts/stress.py 500 50

# 2) sustained load (shows throughput/latency graphs for the report)
locust -f loadtest/locustfile.py --host http://localhost:8000      # UI on :8089

# 3) node failure demo: run while locust is running
docker stop roach2        # app keeps serving (watch Locust + HAProxy stats + DB Console)
sleep 60
docker start roach2       # node rejoins and catches up
curl localhost:8000/stats # total_balance must be unchanged
```
Node utilisation: DB Console -> Metrics -> *SQL Queries* / *SQL Connections* per node (all 3 should show activity), and `requests served per DB node` printed by `stress.py`.

## Files
`docker-compose.yml`, `haproxy.cfg`, `db/schema.sql`, `docs/erd.png`, `docs/Project_Report.pdf`, `docs/screenshots/`, `app/`, `scripts/`, `loadtest/`.

## ERD
```mermaid
erDiagram
    ACCOUNTS ||--o{ TRANSFERS : "sends (from_account)"
    ACCOUNTS ||--o{ TRANSFERS : "receives (to_account)"
    ACCOUNTS { uuid id PK
               string owner
               decimal balance
               timestamptz created_at }
    TRANSFERS { uuid id PK
                uuid idempotency_key UK
                uuid from_account FK
                uuid to_account FK
                decimal amount
                timestamptz created_at }
```
