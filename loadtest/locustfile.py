"""Locust load test.  Run: locust -f loadtest/locustfile.py --host http://localhost:8000
Open http://localhost:8089 -> e.g. 100 users, spawn rate 10."""
import json
import random
import uuid
from pathlib import Path
import requests
from locust import HttpUser, between, events, task

ACCOUNTS_FILE = Path(__file__).resolve().parent.parent / "accounts.json"
IDS = []
HOT = []   # small hot set => contention => serialization retries


def _load_or_seed_accounts(host: str):
    global IDS, HOT
    if ACCOUNTS_FILE.exists():
        loaded = json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
        if len(loaded) >= 5:
            IDS = loaded
            HOT = IDS[:5]
            return
    base = (host or "http://localhost:8000").rstrip("/")
    print(f"accounts.json missing or incomplete at {ACCOUNTS_FILE}; seeding 20 accounts...")
    with requests.Session() as sess:
        loaded = []
        for i in range(20):
            r = sess.post(f"{base}/accounts", json={"owner": f"locust_user_{i}", "balance": "1000.00"}, timeout=30)
            r.raise_for_status()
            loaded.append(r.json()["id"])
    ACCOUNTS_FILE.write_text(json.dumps(loaded), encoding="utf-8")
    IDS = loaded
    HOT = IDS[:5]


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    _load_or_seed_accounts(environment.host)


class BankUser(HttpUser):
    wait_time = between(0.01, 0.1)

    def on_start(self):
        self.sent = []
        if not IDS:
            _load_or_seed_accounts(self.host)

    @task(8)
    def transfer(self):
        pool = HOT if random.random() < 0.3 else IDS
        a, b = random.sample(pool, 2)
        key = str(uuid.uuid4())
        self.sent.append((key, a, b))
        self.sent = self.sent[-50:]
        self.client.post("/transfer", name="/transfer",
                         json={"idempotency_key": key, "from_account": a, "to_account": b, "amount": "1.00"})

    @task(1)
    def resend_duplicate(self):          # idempotent send: replaying an old key must be harmless
        if self.sent:
            key, a, b = random.choice(self.sent)
            self.client.post("/transfer", name="/transfer (duplicate)",
                             json={"idempotency_key": key, "from_account": a, "to_account": b, "amount": "1.00"})

    @task(1)
    def read(self):
        self.client.get(f"/accounts/{random.choice(IDS)}", name="/accounts/[id]")
