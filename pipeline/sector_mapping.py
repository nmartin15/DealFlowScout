"""
Unified keyword-to-sector mapping used by all scrapers.

Each entry maps a list of lowercase keywords to a canonical sector from
pipeline.constants.ALLOWED_SECTORS.  Scrapers feed in their source-specific
labels (HN title words, PH topic names/slugs, YC tag text) and get back
a single canonical sector string.
"""
from typing import List, Sequence, Tuple

# Canonical keyword -> sector rules.  Order matters: first match wins.
SECTOR_KEYWORD_RULES: List[Tuple[List[str], str]] = [
    (["fintech", "banking", "payments"], "Fintech"),
    (["health", "healthcare", "medical", "biotech", "health & fitness"], "Healthtech"),
    (["crypto", "web3", "blockchain"], "Web3"),
    (["climate", "carbon", "clean", "energy", "solar", "cleantech"], "Cleantech"),
    (["space", "aerospace"], "Space"),
    (["developer tools", "developer-tools", "api", "dev tools"], "Developer Tools"),
    (["saas", "b2b saas", "b2b", "productivity", "analytics"], "B2B SaaS"),
    (["materials", "mining"], "Materials"),
    (["pharmaceuticals"], "Pharmaceuticals"),
]


def map_keywords_to_sector(keywords: Sequence[str]) -> str:
    """
    Match a sequence of lowercase keyword strings against SECTOR_KEYWORD_RULES.

    Args:
        keywords: Lowercased strings from any source (title words, topic
                  names, tag labels, etc.).

    Returns:
        The first matching canonical sector, or ``"Other"`` if nothing matches.
    """
    if not keywords:
        return "Other"
    combined = " ".join(keywords).lower()
    for rule_keywords, sector in SECTOR_KEYWORD_RULES:
        if any(kw in combined for kw in rule_keywords):
            return sector
    return "Other"
