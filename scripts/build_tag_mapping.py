import os
import sys
import json
import sqlite3
from typing import Dict, Tuple

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import init_db  # noqa: E402


# Prime labels universe (canonical sectors)
PRIME_LABELS = [
    "Politics", "Sports", "Crypto", "Earnings", "Geopolitics",
    "Tech", "Culture", "World", "Economy", "Trump", "Elections", "Mentions",
]


# Heuristic keyword buckets (lowercased)
KEYWORDS = {
    "Trump": {
        "trump", "maga", "donald-trump", "trump-presidency", "s-trump",
    },
    "Elections": {
        "election", "elections", "us-election", "uptspt-election", "governor",
        "senate", "presidential", "vote", "ballot", "primary", "midterms",
        "house-races", "swing-states", "state-presidential-election",
    },
    "Mentions": {"mention", "mentions", "mention-markets", "elon-tweets", "tweets"},
    "Sports": {
        "sports", "nba", "nfl", "mlb", "nhl", "soccer", "golf", "tennis",
        "olympic", "olympics", "tournament", "cup", "league", "fifa", "ufc",
        "boxing", "racing", "motorsport", "f1", "atp", "wta", "pga", "ncaa",
        "epl", "cfb", "cbb", "euro", "world-cup", "championship", "draft",
    },
    "Crypto": {
        "crypto", "bitcoin", "btc", "ethereum", "eth", "airdrop", "nft",
        "token", "exchange", "stablecoin", "defi", "layer", "web3", "altcoin",
    },
    "Tech": {
        "tech", "ai", "openai", "nvidia", "apple", "internet", "app-store",
        "software", "hardware", "smart", "apps", "spacex", "tesla",
    },
    "Economy": {
        "economy", "economic", "inflation", "macro", "cpi", "employment",
        "unemployment", "gdp", "treasuries", "rates", "fed", "ecb",
        "stock-market", "stocks", "finance", "financial", "commodities",
    },
    "Earnings": {"earnings", "quarter", "q1", "q2", "q3", "q4", "guidance"},
    "Geopolitics": {
        "geopolitics", "war", "conflict", "international", "foreign", "military",
        "ceasefire", "relations",
    },
    "Culture": {
        "culture", "pop-culture", "music", "celeb", "entertainment", "movies",
        "awards", "taylor", "kanye", "mrbeast", "box-office", "reality-tv",
    },
    # World is handled by country/region detection primarily
}


# Basic country/region detection from common slugs/names (lowercased)
COUNTRIES = {
    # A focused subset; extend as needed
    "usa", "us", "america", "united-states", "uk", "united-kingdom", "england",
    "ireland", "france", "germany", "spain", "italy", "poland", "belgium",
    "sweden", "finland", "norway", "switzerland", "austria", "croatia",
    "lithuania", "greece", "netherlands", "romania", "czechia", "hungary",
    "china", "india", "iran", "qatar", "yemen", "syria", "ukraine", "israel",
    "russia", "brazil", "argentina", "canada", "australia", "chile", "mexico",
    "japan", "south-korea", "philippines",
}
REGIONS = {"europe", "world", "middle-east", "south-america", "north-america", "africa", "asia", "oceania"}


def tag_to_sector(name: str, slug: str) -> str:
    n = (name or "").strip().lower()
    s = (slug or "").strip().lower()

    # 1) country/region → World
    for token in (n, s):
        if token in COUNTRIES or token in REGIONS:
            return "World"

    # 2) explicit special-case buckets
    for sector, words in KEYWORDS.items():
        for token in (n, s):
            for w in words:
                if w in token:
                    return sector

    # 3) fallback heuristics
    if any(k in s for k in ("election", "senate", "governor", "president")):
        return "Elections"
    if any(k in s for k in ("olymp", "cup", "league")):
        return "Sports"
    if any(k in s for k in ("inflation", "macro", "econom", "cpi", "treasur", "fed", "ecb")):
        return "Economy"
    if any(k in s for k in ("war", "geopolit", "conflict", "international")):
        return "Geopolitics"

    return "Other"


def main() -> None:
    init_db()
    db_path = os.path.join('data', 'polymarket.db')
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT id, name, slug FROM tags").fetchall()

    mapping: Dict[str, str] = {}
    counts: Dict[str, int] = {}
    for tag_id, name, slug in rows:
        sector = tag_to_sector(name or "", slug or "")
        # map both slug and name (lowercased) to sector for robust lookup
        if slug:
            mapping[str(slug).strip().lower()] = sector
        if name:
            mapping[str(name).strip().lower()] = sector
        counts[sector] = counts.get(sector, 0) + 1

    os.makedirs('data', exist_ok=True)
    out_path = os.path.join('data', 'tag_sector_map.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)

    # Simple summary
    total = sum(counts.values())
    print(f"Wrote {len(mapping)} tag→sector entries to {out_path} (from {total} tags)")
    print("Breakdown:")
    for k in sorted(counts.keys()):
        print(f"  {k}: {counts[k]}")


if __name__ == "__main__":
    main()

