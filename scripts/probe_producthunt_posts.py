"""
Fetch one Product Hunt post and print URL-like fields.
"""
import os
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
    query = """
    query {
      posts(first: 1, order: VOTES) {
        nodes {
          id
          name
          slug
          website
          url
          productLinks {
            type
            url
          }
        }
      }
    }
    """
    r = requests.post(
        "https://api.producthunt.com/v2/api/graphql",
        json={"query": query},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=20,
    )
    print("status:", r.status_code)
    print(r.text[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

