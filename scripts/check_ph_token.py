"""
Quick check: is PRODUCTHUNT_API_KEY loaded from config/.env and what does PH API return?
Run from project root: python scripts/check_ph_token.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

# Load config/.env the same way the app does
env_file = ROOT / "config" / ".env"
if env_file.is_file():
    load_dotenv(env_file)
    print(f"Loaded: {env_file}")
else:
    print(f"Not found: {env_file}")
    sys.exit(1)

key = os.getenv("PRODUCTHUNT_API_KEY")
if not key:
    print("PRODUCTHUNT_API_KEY is not set after load_dotenv.")
    sys.exit(1)

key = key.strip()
print(f"PRODUCTHUNT_API_KEY: set, length={len(key)}, first_char={repr(key[0]) if key else 'n/a'}")

# One GraphQL request
import requests
url = "https://api.producthunt.com/v2/api/graphql"
headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
payload = {"query": "query { posts(first: 1) { nodes { id name } } }"}
r = requests.post(url, json=payload, headers=headers, timeout=10)
print(f"PH API response: status={r.status_code}")
if r.status_code != 200:
    print(f"  Body: {r.text[:500]}")
else:
    print("  OK - token works.")
