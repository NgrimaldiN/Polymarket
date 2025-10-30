import os,sys
sys.path.insert(0,os.path.abspath(os.path.join(os.path.dirname(__file__),'..','src')))
from polymarket.api import get_trades_from_market
from polymarket.db import save_trades
from polymarket.db import init_db, get_trade_checkpoint, set_trade_checkpoint


import sqlite3

def main():
    import argparse

    parser = argparse.ArgumentParser(description='Ingest trades for all markets in DB')
    parser.add_argument('--max-pages', type=int, default=None, help='Cap number of pages per market (each ~500 rows)')
    parser.add_argument('--sleep', type=float, default=0.0, help='Seconds to sleep between pages (politeness)')
    args = parser.parse_args()

    init_db()
    conn=sqlite3.connect('data/polymarket.db')
    pairs=conn.execute("Select distinct market_id, event_id from markets where market_id is not null and event_id is not null").fetchall()
    for market_id,event_id in pairs:
        print(f"Fetching trades for market {market_id} (event {event_id})...")
        # Optional: read checkpoint (future optimization; not filtering yet)
        _last_ts, _last_tx = get_trade_checkpoint(str(event_id), str(market_id))

        # Fetch pages (API caps ~500/page). max_pages improves visibility and bounds work.
        trades=get_trades_from_market(eventId=str(event_id), marketId=str(market_id), limit=500, max_pages=args.max_pages, sleep=args.sleep)

        # Save trades with explicit linkage
        n=save_trades(trades, default_market_id=str(market_id),default_event_id=str(event_id))

        # Update checkpoint with newest timestamp/hash seen
        last_seen_ts = max((int(t.get('timestamp')) for t in trades if t.get('timestamp') is not None), default=None)
        last_seen_tx = next((t.get('transactionHash') for t in sorted(trades, key=lambda r: r.get('timestamp') or 0, reverse=True) if t.get('transactionHash')), None)
        set_trade_checkpoint(str(event_id), str(market_id), last_seen_ts, last_seen_tx)

        print(f"Saved {n} trades for market {market_id} (event {event_id})")

if __name__=="__main__":
    main()
