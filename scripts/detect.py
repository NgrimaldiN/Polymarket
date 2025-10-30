import os
import sys
import sqlite3
import argparse

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import init_db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Detect top potential insiders by sector")
    parser.add_argument("--db", default=os.path.join("data", "polymarket.db"), help="Path to SQLite DB")
    parser.add_argument("--min-share", type=float, default=0.90, help="Min share of trades in primary label (0-1)")
    parser.add_argument("--min-winrate", type=float, default=0.60, help="Min winrate within that label (0-1)")
    parser.add_argument("--min-positions", type=int, default=5, help="Min closed positions in that label")
    parser.add_argument("--limit", type=int, default=10, help="Number of users to return")
    parser.add_argument("--exclude-other", action="store_true", help="Exclude users whose primary label is 'Other'")
    args = parser.parse_args()

    init_db()

    other_filter = "AND pl.sector <> 'Other'" if args.exclude_other else ""

    q = f"""
    WITH trade_counts AS (
      SELECT
        t.proxy_wallet AS user,
        COALESCE(e.prime_label, 'Other') AS label,
        COUNT(*) AS fills
      FROM trades t
      LEFT JOIN events e ON e.id = t.event_id
      GROUP BY t.proxy_wallet, e.prime_label
    ),
    trade_totals AS (
      SELECT user, SUM(fills) AS total_fills FROM trade_counts GROUP BY user
    ),
    trade_shares AS (
      SELECT
        c.user,
        c.label,
        c.fills,
        (1.0 * c.fills) / NULLIF(tt.total_fills, 0) AS share,
        RANK() OVER (PARTITION BY c.user ORDER BY c.fills DESC) AS rnk
      FROM trade_counts c
      JOIN trade_totals tt USING(user)
    ),
    primary_label AS (
      SELECT user, label AS sector, fills, share
      FROM trade_shares
      WHERE rnk = 1
    ),
    overall_pnl AS (
      SELECT p.user, SUM(COALESCE(p.realized_pnl, 0.0)) AS total_pnl
      FROM positions p
      GROUP BY p.user
    ),
    win_by_label AS (
      SELECT
        p.user,
        COALESCE(e.prime_label, 'Other') AS label,
        COUNT(*) AS positions,
        AVG(CASE WHEN COALESCE(p.realized_pnl, 0.0) > 0 THEN 1.0 ELSE 0.0 END) AS winrate,
        SUM(COALESCE(p.realized_pnl, 0.0)) AS pnl,
        MIN(p.end_date) AS oldest_pos,
        MAX(p.end_date) AS newest_pos
      FROM positions p
      LEFT JOIN events e ON e.id = p.event_id
      GROUP BY p.user, e.prime_label
    )
    SELECT
      pl.user,
      pl.sector,
      ROUND(pl.share, 3) AS share,
      ROUND(w.winrate, 3) AS winrate,
      w.positions,
      ROUND(w.pnl, 2) AS pnl,
      pl.fills,
      w.newest_pos AS most_recent_position,
      w.oldest_pos AS oldest_position
    FROM primary_label pl
    LEFT JOIN win_by_label w
      ON w.user = pl.user AND w.label = pl.sector
    JOIN overall_pnl op ON op.user = pl.user
    WHERE pl.share >= {args.min_share}
      AND w.winrate >= {args.min_winrate}
      AND w.positions >= {args.min_positions}
      AND op.total_pnl > 0
      {other_filter}
    ORDER BY w.winrate DESC, w.positions DESC, w.pnl DESC
    LIMIT {args.limit}
    ;
    """

    with sqlite3.connect(args.db) as conn:
        cur = conn.cursor()
        rows = cur.execute(q).fetchall()

    if not rows:
        print("No potential insiders found with current thresholds.")
        return

    # Print a simple table
    headers = [
        "user",
        "sector",
        "share",
        "winrate",
        "positions",
        "pnl",
        "fills",
        "most_recent_position",
        "oldest_position",
    ]
    widths = [
        42,   # user
        12,   # sector
        8,    # share
        8,    # winrate
        10,   # positions
        12,   # pnl
        8,    # fills
        20,   # most_recent_position
        20,   # oldest_position
    ]

    def fmt_row(row):
        return " ".join(str(col).ljust(w) for col, w in zip(row, widths))

    print(fmt_row(headers))
    print(" ".join("-" * w for w in widths))
    for r in rows:
        # Ensure we print exactly the expected number of columns
        r = list(r)
        if len(r) < len(headers):
            r += [""] * (len(headers) - len(r))
        print(fmt_row(r[:len(headers)]))


if __name__ == "__main__":
    main()
