"""Locust load test.  Run: locust -f loadtest/locustfile.py --host http://localhost:8000
Open http://localhost:8089 -> e.g. 100 users, spawn rate 10."""
import json, random, uuid
from locust import HttpUser, between, task

IDS = json.load(open("accounts.json"))
HOT = IDS[:5]   # small hot set => contention => serialization retries


class BankUser(HttpUser):
    wait_time = between(0.01, 0.1)

    def on_start(self):
        self.sent = []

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
