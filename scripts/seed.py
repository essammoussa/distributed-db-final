"""Create N accounts through the API and save their ids to accounts.json.
Usage: python scripts/seed.py [N=100] [balance=1000]"""
import json
import sys
from pathlib import Path
import requests

API = "http://localhost:8000"
ACCOUNTS_FILE = Path(__file__).resolve().parent.parent / "accounts.json"


def seed(n: int = 100, bal: str = "1000"):
    with requests.Session() as sess:
        ids = []
        for i in range(n):
            r = sess.post(f"{API}/accounts", json={"owner": f"user{i}", "balance": bal}, timeout=30)
            r.raise_for_status()
            ids.append(r.json()["id"])
        ACCOUNTS_FILE.write_text(json.dumps(ids), encoding="utf-8")
        stats = sess.get(f"{API}/stats", timeout=30).json()
    print(f"created {len(ids)} accounts in {ACCOUNTS_FILE}; stats: {stats}")
    return ids


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    bal = sys.argv[2] if len(sys.argv) > 2 else "1000"
    seed(n, bal)
