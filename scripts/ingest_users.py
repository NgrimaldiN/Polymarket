import os
import sys
import sqlite3

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import (
    init_db,
    save_trades,
    save_positions,
    get_user_checkpoint,
    set_user_checkpoint,
)
from polymarket.api import get_trades_by_user, get_closed_positions


def main() -> None:
    import argparse, time

    parser = argparse.ArgumentParser(description="Ingest closed positions and trades for users found in DB")
    parser.add_argument("--sleep", type=float, default=0.0, help="Seconds to sleep between users (politeness)")
    args = parser.parse_args()

    init_db()

    # Load distinct users from traders table
    with sqlite3.connect('data/polymarket.db') as conn:
        rows = conn.execute(
            "SELECT DISTINCT proxy_wallet FROM traders WHERE proxy_wallet IS NOT NULL"
        ).fetchall()

    users = [r[0] for r in rows]
    if not users:
        print("No users found in traders table yet. Ingest market trades first.")
        return

    for user in users:
        # Optional: current checkpoint (not filtering fetch yet)
        _last_ts, _last_tx = get_user_checkpoint(user)

        # Closed positions (realized PnL)
        positions = get_closed_positions(user)
        n_pos = save_positions(positions, user=user)

        # Full trade history (paginated)
        trades = get_trades_by_user(user, limit=500)
        n = save_trades(trades)

        # Update checkpoint with newest timestamp/hash
        last_seen_ts = max((int(t.get('timestamp')) for t in trades if t.get('timestamp') is not None), default=None)
        last_seen_tx = next(
            (t.get('transactionHash') for t in sorted(trades, key=lambda r: r.get('timestamp') or 0, reverse=True)
             if t.get('transactionHash')),
            None,
        )
        set_user_checkpoint(user, last_seen_ts, last_seen_tx)

        print(f"{n} trades and {n_pos} positions saved for user {user}")
        if args.sleep:
            time.sleep(args.sleep)


if __name__ == "__main__":
    main()
