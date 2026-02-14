"""
Probe Product Hunt GraphQL schema fields for Post.
"""
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "config" / ".env")


def get_token() -> str:
    dev = (os.getenv("PRODUCTHUNT_API_KEY") or "").strip()
    if dev:
        return dev
    cid = (os.getenv("PRODUCTHUNT_CLIENT_ID") or "").strip()
    csec = (os.getenv("PRODUCTHUNT_CLIENT_SECRET") or "").strip()
    if not cid or not csec:
        return ""
    r = requests.post(
        "https://api.producthunt.com/v2/oauth/token",
        json={"client_id": cid, "client_secret": csec, "grant_type": "client_credentials"},
        timeout=15,
    )
    r.raise_for_status()
    return (r.json().get("access_token") or "").strip()


def main() -> int:
    token = get_token()
    if not token:
        print("No Product Hunt token available.")
        return 1
    query = "query { __type(name: \"Post\") { fields { name } } }"
    r = requests.post(
        "https://api.producthunt.com/v2/api/graphql",
        json={"query": query},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=20,
    )
    print("status:", r.status_code)
    data = r.json()
    if "errors" in data:
        print("errors:", data["errors"])
        return 1
    fields = data.get("data", {}).get("__type", {}).get("fields", [])
    names = sorted([f.get("name") for f in fields if isinstance(f, dict)])
    print("field_count:", len(names))
    print("fields:")
    for n in names:
        print(" -", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

