"""Create N accounts through the API and save their ids to accounts.json.
Usage: python scripts/seed.py [N=100] [balance=1000]"""
import json, sys
import requests

API = "http://localhost:8000"
n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
bal = sys.argv[2] if len(sys.argv) > 2 else "1000"
ids = [requests.post(f"{API}/accounts", json={"owner": f"user{i}", "balance": bal}).json()["id"] for i in range(n)]
json.dump(ids, open("accounts.json", "w"))
print(f"created {len(ids)} accounts; stats: {requests.get(API + '/stats').json()}")
