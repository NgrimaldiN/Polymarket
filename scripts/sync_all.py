import os
import sys
import argparse
import sqlite3
import time
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timezone

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import (
    init_db,
    save_events,
    save_trades,
    save_positions,
    get_missing_event_slugs,
    backfill_event_ids,
    assign_prime_labels,
    get_trade_checkpoint,
    set_trade_checkpoint,
    get_user_checkpoint,
    set_user_checkpoint,
)
from polymarket.api import (
    get_events_by_tag,
    get_event_by_slug,
    get_trades_from_market,
    get_trades_by_user,
    get_closed_positions,
)


DEFAULT_PRIORITIES = [
    "Politics", "Sports", "Crypto", "Earnings", "Geopolitics",
    "Tech", "Culture", "World", "Economy", "Trump", "Elections", "Mentions",
]


def ingest_events_for_tags(tags: List[str]) -> int:
    total = 0
    for tag in tags:
        try:
            payload = get_events_by_tag(tag)
            if isinstance(payload, dict):
                events = payload.get("events", [])
                tag_payload = payload
            else:
                events = payload or []
                tag_payload = {"id": str(tag), "slug": str(tag)}
            total += save_events(events, tag_payload)
            print(f"[events] tag={tag} -> saved {len(events)} events")
        except Exception as e:
            print(f"[events] tag={tag} failed: {e}")
    return total


def _parse_iso_z(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        if s.endswith('Z'):
            s = s[:-1] + '+00:00'
        return datetime.fromisoformat(s)
    except Exception:
        return None


def ingest_market_trades(max_pages: int | None = None, sleep: float = 0.0, skip_fresh_hours: float = 0.0, resume_fast_pages: Optional[int] = None) -> None:
    with sqlite3.connect('data/polymarket.db') as conn:
        pairs = conn.execute(
            "SELECT DISTINCT market_id, event_id FROM markets WHERE market_id IS NOT NULL AND event_id IS NOT NULL"
        ).fetchall()

    for market_id, event_id in pairs:
        # Optional freshness skip
        skip = False
        if skip_fresh_hours > 0:
            with sqlite3.connect('data/polymarket.db') as conn:
                row = conn.execute(
                    "SELECT last_run_at FROM trade_ingest_state WHERE event_id=? AND market_id=?",
                    (str(event_id), str(market_id)),
                ).fetchone()
            if row and row[0]:
                ts = _parse_iso_z(row[0])
                if ts:
                    age_hours = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds() / 3600.0
                    if age_hours < skip_fresh_hours:
                        skip = True
        if skip:
            print(f"[trades] market={market_id} event={event_id} skipped (fresh)")
            continue

        # If we have a checkpoint already and resume_fast_pages is set, prefer that cap
        eff_max_pages = max_pages
        if resume_fast_pages is not None:
            last_ts, _ = get_trade_checkpoint(str(event_id), str(market_id))
            if last_ts is not None:
                eff_max_pages = resume_fast_pages if eff_max_pages is None else min(eff_max_pages, resume_fast_pages)

        rows: List[Dict[str, Any]] = get_trades_from_market(
            eventId=str(event_id), marketId=str(market_id), limit=500, max_pages=eff_max_pages, sleep=sleep
        )
        n = save_trades(rows, default_market_id=str(market_id), default_event_id=str(event_id))

        last_seen_ts = max((int(r.get('timestamp')) for r in rows if r.get('timestamp') is not None), default=None)
        last_seen_tx = next((r.get('transactionHash') for r in sorted(rows, key=lambda r: r.get('timestamp') or 0, reverse=True) if r.get('transactionHash')), None)
        set_trade_checkpoint(str(event_id), str(market_id), last_seen_ts, last_seen_tx)

        print(f"[trades] market={market_id} event={event_id} saved={n}")


def ingest_user_data_from_db(max_pages: int | None = None, sleep: float = 0.0, skip_fresh_hours: float = 0.0, resume_fast_pages: Optional[int] = None) -> None:
    # Derive users from traders table; fall back to trades if empty
    with sqlite3.connect('data/polymarket.db') as conn:
        rows = conn.execute("SELECT DISTINCT proxy_wallet FROM traders WHERE proxy_wallet IS NOT NULL").fetchall()
        users = [r[0] for r in rows]
        if not users:
            rows = conn.execute("SELECT DISTINCT proxy_wallet FROM trades WHERE proxy_wallet IS NOT NULL").fetchall()
            users = [r[0] for r in rows]

    if not users:
        print("[users] no wallets found in DB yet")
        return

    for user in users:
        # Optional freshness skip
        if skip_fresh_hours > 0:
            with sqlite3.connect('data/polymarket.db') as conn:
                row = conn.execute(
                    "SELECT last_run_at FROM user_ingest_state WHERE user=?",
                    (user,),
                ).fetchone()
            if row and row[0]:
                ts = _parse_iso_z(row[0])
                if ts:
                    age_hours = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds() / 3600.0
                    if age_hours < skip_fresh_hours:
                        print(f"[users] user={user} skipped (fresh)")
                        continue
        # Closed positions for realized PnL
        try:
            positions = get_closed_positions(user)
            n_pos = save_positions(positions, user=user)
        except Exception as e:
            print(f"[users] positions user={user} failed: {e}")
            n_pos = 0

        # Trades history
        try:
            eff_max_pages = max_pages
            if resume_fast_pages is not None:
                last_ts, _ = get_user_checkpoint(user)
                if last_ts is not None:
                    eff_max_pages = resume_fast_pages if eff_max_pages is None else min(eff_max_pages, resume_fast_pages)
            rows = get_trades_by_user(user, limit=500, max_pages=eff_max_pages, sleep=sleep)
            n_tr = save_trades(rows)
            last_seen_ts = max((int(r.get('timestamp')) for r in rows if r.get('timestamp') is not None), default=None)
            last_seen_tx = next((r.get('transactionHash') for r in sorted(rows, key=lambda r: r.get('timestamp') or 0, reverse=True) if r.get('transactionHash')), None)
            set_user_checkpoint(user, last_seen_ts, last_seen_tx)
        except Exception as e:
            print(f"[users] trades user={user} failed: {e}")
            n_tr = 0

        print(f"[users] user={user} positions_saved={n_pos} trades_saved={n_tr}")


def enrich_missing_events() -> None:
    slugs = get_missing_event_slugs()
    if not slugs:
        print("[enrich] no missing event slugs")
        return
    saved = 0
    for slug in slugs:
        try:
            ev = get_event_by_slug(slug)
            if isinstance(ev, dict):
                saved += save_events([ev], tag=None)
        except Exception as e:
            print(f"[enrich] slug={slug} failed: {e}")
    backfill_event_ids()
    print(f"[enrich] saved/updated {saved} events and backfilled IDs")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync everything based on DB contents and optional tag seeds")
    parser.add_argument("--tags", help="Comma-separated tag ids/slugs to seed events")
    parser.add_argument("--market-max-pages", type=int, default=None, help="Cap market trade pages (debug/perf)")
    parser.add_argument("--user-max-pages", type=int, default=None, help="Cap user trade pages (debug/perf)")
    parser.add_argument("--sleep", type=float, default=0.0, help="Sleep seconds between pages/loops")
    parser.add_argument("--assign-prime-labels", action="store_true", help="Assign events.prime_label using defaults or mapping")
    parser.add_argument("--mapping", help="Path to tag→sector JSON mapping used for prime labels")
    parser.add_argument("--skip-fresh-hours", type=float, default=0.0, help="Skip scopes ingested within the last N hours")
    parser.add_argument("--resume-fast-pages", type=int, default=None, help="If a checkpoint exists, cap pages to this for quick resumes")
    args = parser.parse_args()

    init_db()

    # 1) Optional: ingest events for provided tags
    if args.tags:
        tags = [t.strip() for t in args.tags.split(',') if t.strip()]
        ingest_events_for_tags(tags)

    # 2) Trades by market pairs found in DB
    ingest_market_trades(max_pages=args.market_max_pages, sleep=args.sleep, skip_fresh_hours=args.skip_fresh_hours, resume_fast_pages=args.resume_fast_pages)

    # 3) User data (positions + trades) discovered from DB
    ingest_user_data_from_db(max_pages=args.user_max_pages, sleep=args.sleep, skip_fresh_hours=args.skip_fresh_hours, resume_fast_pages=args.resume_fast_pages)

    # 4) Enrich missing events by slug and backfill IDs
    enrich_missing_events()

    # 5) Assign prime labels if requested
    if args.assign_prime_labels:
        mapping = None
        if args.mapping and os.path.exists(args.mapping):
            import json
            with open(args.mapping, 'r', encoding='utf-8') as f:
                mapping = json.load(f)
        n = assign_prime_labels(DEFAULT_PRIORITIES, mapping=mapping)
        print(f"[labels] assigned prime_label for {n} events")


if __name__ == "__main__":
    main()
