"""Concurrency stress test + correctness checks.
 0. Multiple concurrent account insertions (POST /accounts)
 1. Many concurrent transfers / transfer insertions (half between the SAME 2 accounts => serialization retries)
 2. Duplicate sends (same idempotency key sent 5x concurrently => must apply once)
 3. Verifies total money is unchanged and shows which DB node served each request.
Usage: python scripts/stress.py [requests=500] [threads=50]"""
import json, random, sys, uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import requests

API = "http://localhost:8000"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 500
T = int(sys.argv[2]) if len(sys.argv) > 2 else 50
ids = json.load(open("accounts.json"))
hot_a, hot_b = ids[0], ids[1]


def create_acct(i):
    try:
        r = requests.post(f"{API}/accounts", json={"owner": f"stress_user_{i}", "balance": "0.00"}, timeout=30)
        return r.status_code, r.json()
    except Exception as e:
        return 0, {"error": str(e)}


with ThreadPoolExecutor(T) as ex:
    ins = list(ex.map(create_acct, range(20)))
ins_codes = Counter(c for c, _ in ins)
print(f"[0] 20 concurrent account insertions, {T} threads -> status codes {dict(ins_codes)}")

before = Decimal(requests.get(f"{API}/stats").json()["total_balance"])


def send(key=None, a=None, b=None):
    a, b = (a, b) if a else tuple(random.sample(ids, 2))
    body = {"idempotency_key": key or str(uuid.uuid4()), "from_account": a, "to_account": b, "amount": "1.00"}
    try:
        r = requests.post(f"{API}/transfer", json=body, timeout=60)
        return r.status_code, r.json()
    except Exception as e:
        return 0, {"error": str(e)}


def job(i):
    return send(a=hot_a, b=hot_b) if i % 2 == 0 else send()   # even i => hot accounts (contention)


with ThreadPoolExecutor(T) as ex:
    res = list(ex.map(job, range(N)))
codes = Counter(c for c, _ in res)
nodes = Counter(b.get("node") for c, b in res if c == 200)
print(f"[1] {N} concurrent transfers, {T} threads -> status codes {dict(codes)}")
print(f"    requests served per DB node: {dict(nodes)}")

key = str(uuid.uuid4())
with ThreadPoolExecutor(5) as ex:
    dup = list(ex.map(lambda _: send(key=key, a=ids[2], b=ids[3]), range(5)))
print(f"[2] same key sent 5x concurrently -> distinct transfer_ids: {len({b.get('transfer_id') for _, b in dup})} (must be 1)")

after = Decimal(requests.get(f"{API}/stats").json()["total_balance"])
print(f"[3] total balance before={before} after={after} -> {'OK (conserved)' if before == after else 'MISMATCH!'}")
print("    metrics:", requests.get(f"{API}/metrics").json())
