import os
import sys
import sqlite3
from datetime import datetime, timezone

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import init_db  # noqa: E402


def now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0, tzinfo=timezone.utc).isoformat().replace('+00:00', 'Z')


def main() -> None:
    init_db()

    db_path = os.path.join('data', 'polymarket.db')
    as_of = now_iso()

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()

        # Ensure metrics table exists
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_label_metrics (
              user       TEXT,
              label      TEXT,
              positions  INTEGER,
              pnl        REAL,
              avg_pnl    REAL,
              winrate    REAL,
              as_of      TEXT,
              PRIMARY KEY (user, label, as_of)
            );
            """
        )

        # Insert snapshot from positions (realized PnL by event prime label)
        cur.execute(
            """
            INSERT OR REPLACE INTO user_label_metrics(user, label, positions, pnl, avg_pnl, winrate, as_of)
            SELECT
              p.user,
              COALESCE(e.prime_label, 'Other') AS label,
              COUNT(*) AS positions,
              SUM(COALESCE(p.realized_pnl, 0.0)) AS pnl,
              AVG(COALESCE(p.realized_pnl, 0.0)) AS avg_pnl,
              AVG(CASE WHEN COALESCE(p.realized_pnl, 0.0) > 0 THEN 1.0 ELSE 0.0 END) AS winrate,
              ? AS as_of
            FROM positions p
            LEFT JOIN events e ON e.id = p.event_id
            GROUP BY p.user, e.prime_label
            ;
            """,
            (as_of,),
        )

        # Count rows for this snapshot
        cnt = cur.execute(
            "SELECT COUNT(*) FROM user_label_metrics WHERE as_of = ?",
            (as_of,),
        ).fetchone()[0]
        conn.commit()

    print(f"Derived metrics snapshot at {as_of}: {cnt} user-label rows")


if __name__ == "__main__":
    main()

