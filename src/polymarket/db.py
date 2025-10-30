import sqlite3
import json
import os
import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
def init_db():
    conn=sqlite3.connect('data/polymarket.db')
    cur=conn.cursor()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS tags (
      id   TEXT PRIMARY KEY,
      name TEXT,
      slug TEXT
    );

    CREATE TABLE IF NOT EXISTS events (
      id         TEXT PRIMARY KEY,
      slug       TEXT UNIQUE,
      title      TEXT,
      startDate  TEXT,
      endDate    TEXT,
      active     INTEGER,  -- booleans as 0/1
      closed     INTEGER,  -- booleans as 0/1
      volume     REAL
    );

    CREATE TABLE IF NOT EXISTS event_tags (
      event_id    TEXT,
      tag_id      TEXT,
      is_primary  INTEGER DEFAULT 0,
      PRIMARY KEY (event_id, tag_id)
    );

    CREATE TABLE IF NOT EXISTS markets (
      market_id  TEXT PRIMARY KEY,
      event_id   TEXT,
      slug       TEXT,
      title      TEXT
    );

    CREATE TABLE IF NOT EXISTS trades (
      trade_id         TEXT PRIMARY KEY,
      transaction_hash TEXT,
      proxy_wallet     TEXT,
      asset            TEXT,
      condition_id     TEXT,
      market_id        TEXT,
      event_id         TEXT,
      event_slug       TEXT,
      outcome          TEXT,
      outcome_index    INTEGER,
      side             TEXT,
      size             REAL,
      price            REAL,
      timestamp        INTEGER,
      name             TEXT,
      pseudonym        TEXT
    );

    CREATE INDEX IF NOT EXISTS trades_by_user   ON trades(proxy_wallet, timestamp DESC);
    CREATE INDEX IF NOT EXISTS trades_by_market ON trades(market_id, timestamp DESC);
    CREATE INDEX IF NOT EXISTS trades_by_event  ON trades(event_id, timestamp DESC);

    CREATE TABLE IF NOT EXISTS traders (
      proxy_wallet  TEXT PRIMARY KEY,
      name          TEXT,
      pseudonym     TEXT,
      bio           TEXT,
      first_seen_ts INTEGER,
      last_seen_ts  INTEGER
    );

    -- Ingestion checkpoints (per market and per user) for incremental runs
    CREATE TABLE IF NOT EXISTS trade_ingest_state (
      event_id     TEXT NOT NULL,
      market_id    TEXT NOT NULL,
      last_seen_ts INTEGER,
      last_seen_tx TEXT,
      last_run_at  TEXT,
      PRIMARY KEY (event_id, market_id)
    );

    CREATE TABLE IF NOT EXISTS user_ingest_state (
      user         TEXT PRIMARY KEY,
      last_seen_ts INTEGER,
      last_seen_tx TEXT,
      last_run_at  TEXT
    );

    -- Positions snapshot per user+asset (used for PnL)
    CREATE TABLE IF NOT EXISTS positions (
      user                   TEXT,
      asset                  TEXT,
      condition_id           TEXT,
      event_slug             TEXT,
      event_id               TEXT,
      outcome                TEXT,
      outcome_index          INTEGER,
      size                   REAL,
      avg_price              REAL,
      total_bought           REAL,
      current_value          REAL,
      cur_price              REAL,
      cash_pnl               REAL,
      percent_pnl            REAL,
      realized_pnl           REAL,
      percent_realized_pnl   REAL,
      end_date               TEXT,
      redeemable             INTEGER,
      mergeable              INTEGER,
      negative_risk          INTEGER,
      last_updated           TEXT,
      PRIMARY KEY (user, asset)
    );

    CREATE INDEX IF NOT EXISTS positions_by_event ON positions(event_id, event_slug);
    """)
    conn.commit()
    # Ensure events.prime_label column exists (SQLite lacks IF NOT EXISTS for columns)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall()]
        if 'prime_label' not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN prime_label TEXT")
            conn.commit()
    except Exception:
        pass
    conn.close()


def save_events(events, tag, db_url: str = "sqlite:///data/polymarket.db") -> int:
    """Persist a list of event dicts and link them to tags and markets.

    Parameters
    - events: list of event JSON dicts (from Gamma tag payload)
    - tag: driving tag payload or identifier; can be dict with id/name/slug or a string id/slug
    - db_url: like 'sqlite:///data/polymarket.db' (default)

    Returns
    - count of events processed

    Notes
    - Call init_db() once before using this to ensure tables exist.
    - Booleans are stored as INTEGER 0/1 in SQLite.
    """
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()

        # Normalize the driving tag (if provided)
        tag_id = None
        tag_name = None
        tag_slug = None
        if isinstance(tag, dict):
            tag_id = str(tag.get('id') or tag.get('slug') or '') or None
            tag_name = tag.get('name') or tag.get('label')
            tag_slug = tag.get('slug')
        elif isinstance(tag, (str, int)):
            tag_id = str(tag)

        if tag_id:
            cur.execute(
                """
                INSERT INTO tags(id, name, slug) VALUES(?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  name = excluded.name,
                  slug = excluded.slug
                """,
                (tag_id, tag_name, tag_slug),
            )

        def _to_int_bool(v):
            if v is None:
                return None
            return 1 if bool(v) else 0

        def _to_float(v):
            try:
                return float(v) if v is not None else None
            except Exception:
                return None

        count = 0
        for ev in (events or []):
            if not isinstance(ev, dict):
                continue
            event_id = str(ev.get('id') or '')
            if not event_id:
                continue

            slug = ev.get('slug')
            title = ev.get('title')
            start_date = ev.get('startDate') or ev.get('start_date')
            end_date = ev.get('endDate') or ev.get('end_date')
            active_i = _to_int_bool(ev.get('active'))
            closed_i = _to_int_bool(ev.get('closed'))
            volume_f = _to_float(ev.get('volume'))

            # Upsert event row
            cur.execute(
                """
                INSERT INTO events(id, slug, title, startDate, endDate, active, closed, volume)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  slug       = COALESCE(excluded.slug, events.slug),
                  title      = COALESCE(excluded.title, events.title),
                  startDate  = COALESCE(excluded.startDate, events.startDate),
                  endDate    = COALESCE(excluded.endDate, events.endDate),
                  active     = COALESCE(excluded.active, events.active),
                  closed     = COALESCE(excluded.closed, events.closed),
                  volume     = COALESCE(excluded.volume, events.volume)
                """,
                (event_id, slug, title, start_date, end_date, active_i, closed_i, volume_f),
            )

            # Link driving tag → event
            if tag_id:
                cur.execute(
                    """
                    INSERT INTO event_tags(event_id, tag_id, is_primary) VALUES(?, ?, ?)
                    ON CONFLICT(event_id, tag_id) DO UPDATE SET
                      is_primary = CASE WHEN excluded.is_primary = 1 THEN 1 ELSE event_tags.is_primary END
                    """,
                    (event_id, tag_id, 0),
                )

            # Ensure all event tags exist + link them
            for t in (ev.get('tags') or []):
                if not isinstance(t, dict):
                    continue
                t_id = str(t.get('id') or t.get('slug') or '')
                if not t_id:
                    continue
                t_name = t.get('name') or t.get('label')
                t_slug = t.get('slug')
                cur.execute(
                    """
                    INSERT INTO tags(id, name, slug) VALUES(?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      name = excluded.name,
                      slug = excluded.slug
                    """,
                    (t_id, t_name, t_slug),
                )
                cur.execute(
                    """
                    INSERT INTO event_tags(event_id, tag_id, is_primary) VALUES(?, ?, ?)
                    ON CONFLICT(event_id, tag_id) DO UPDATE SET
                      is_primary = CASE WHEN excluded.is_primary = 1 THEN 1 ELSE event_tags.is_primary END
                    """,
                    (event_id, t_id, 0),
                )

            # Markets for this event
            for m in (ev.get('markets') or []):
                if not isinstance(m, dict):
                    continue
                market_id = str(m.get('id') or '')
                if not market_id:
                    continue
                m_slug = m.get('slug')
                m_title = m.get('title')
                cur.execute(
                    """
                    INSERT INTO markets(market_id, event_id, slug, title)
                    VALUES(?, ?, ?, ?)
                    ON CONFLICT(market_id) DO UPDATE SET
                      event_id = excluded.event_id,
                      slug     = COALESCE(excluded.slug, markets.slug),
                      title    = COALESCE(excluded.title, markets.title)
                    """,
                    (market_id, event_id, m_slug, m_title),
                )

            count += 1

        conn.commit()
        return count
    finally:
        conn.close()


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def get_trade_checkpoint(event_id: str, market_id: str, db_url: str = "sqlite:///data/polymarket.db") -> Tuple[Optional[int], Optional[str]]:
    """Return (last_seen_ts, last_seen_tx) for a given (event_id, market_id), or (None, None)."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT last_seen_ts, last_seen_tx FROM trade_ingest_state WHERE event_id = ? AND market_id = ?",
            (event_id, market_id),
        ).fetchone()
        if not row:
            return None, None
        return row[0], row[1]
    finally:
        conn.close()


def set_trade_checkpoint(event_id: str, market_id: str, last_seen_ts: Optional[int], last_seen_tx: Optional[str], db_url: str = "sqlite:///data/polymarket.db") -> None:
    """Upsert checkpoint for (event_id, market_id)."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO trade_ingest_state(event_id, market_id, last_seen_ts, last_seen_tx, last_run_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(event_id, market_id) DO UPDATE SET
              last_seen_ts = CASE WHEN excluded.last_seen_ts IS NULL THEN trade_ingest_state.last_seen_ts ELSE MAX(trade_ingest_state.last_seen_ts, excluded.last_seen_ts) END,
              last_seen_tx = COALESCE(excluded.last_seen_tx, trade_ingest_state.last_seen_tx),
              last_run_at  = excluded.last_run_at
            """,
            (event_id, market_id, last_seen_ts, last_seen_tx, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def get_user_checkpoint(user: str, db_url: str = "sqlite:///data/polymarket.db") -> Tuple[Optional[int], Optional[str]]:
    """Return (last_seen_ts, last_seen_tx) for a given user, or (None, None)."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT last_seen_ts, last_seen_tx FROM user_ingest_state WHERE user = ?",
            (user,),
        ).fetchone()
        if not row:
            return None, None
        return row[0], row[1]
    finally:
        conn.close()


def set_user_checkpoint(user: str, last_seen_ts: Optional[int], last_seen_tx: Optional[str], db_url: str = "sqlite:///data/polymarket.db") -> None:
    """Upsert checkpoint for a user."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO user_ingest_state(user, last_seen_ts, last_seen_tx, last_run_at)
            VALUES(?, ?, ?, ?)
            ON CONFLICT(user) DO UPDATE SET
              last_seen_ts = CASE WHEN excluded.last_seen_ts IS NULL THEN user_ingest_state.last_seen_ts ELSE MAX(user_ingest_state.last_seen_ts, excluded.last_seen_ts) END,
              last_seen_tx = COALESCE(excluded.last_seen_tx, user_ingest_state.last_seen_tx),
              last_run_at  = excluded.last_run_at
            """,
            (user, last_seen_ts, last_seen_tx, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def get_missing_event_slugs(db_url: str = "sqlite:///data/polymarket.db") -> List[str]:
    """Return distinct event_slug values referenced in trades or positions with NULL event_id."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT event_slug FROM trades WHERE event_id IS NULL AND event_slug IS NOT NULL
            UNION
            SELECT DISTINCT event_slug FROM positions WHERE event_id IS NULL AND event_slug IS NOT NULL
            """
        ).fetchall()
        return [r[0] for r in rows if r and r[0]]
    finally:
        conn.close()


def backfill_event_ids(db_url: str = "sqlite:///data/polymarket.db") -> None:
    """Set event_id in trades and positions by joining events on slug where missing."""
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        # Backfill trades
        cur.execute(
            """
            UPDATE trades
            SET event_id = (
                SELECT e.id FROM events e WHERE e.slug = trades.event_slug
            )
            WHERE event_id IS NULL AND event_slug IS NOT NULL
            """
        )
        # Backfill positions
        cur.execute(
            """
            UPDATE positions
            SET event_id = (
                SELECT e.id FROM events e WHERE e.slug = positions.event_slug
            )
            WHERE event_id IS NULL AND event_slug IS NOT NULL
            """
        )
        conn.commit()
    finally:
        conn.close()


def assign_prime_labels(priorities: List[str], db_url: str = "sqlite:///data/polymarket.db", mapping: Optional[Dict[str, str]] = None) -> int:
    """Assign events.prime_label using an optional tag->sector mapping, with priority fallback.

    - mapping: dict where keys are tag names/slugs (lowercased), values are canonical sectors
    - priorities: ordered list of sector names to use as fallback if mapping finds no sector
    Returns number of events updated.
    """
    db_path = db_url.replace('sqlite:///','')
    conn = sqlite3.connect(db_path)
    try:
        # Build mapping of event_id -> set(tag names lowercased)
        rows = conn.execute(
            """
            SELECT e.id, GROUP_CONCAT(COALESCE(t.name, t.slug), '\u0001') AS tag_names
            FROM events e
            LEFT JOIN event_tags et ON et.event_id = e.id
            LEFT JOIN tags t ON t.id = et.tag_id
            GROUP BY e.id
            """
        ).fetchall()

        prios = [p.strip() for p in priorities if p and p.strip()]
        prios_l = [p.lower() for p in prios]
        mp = None
        if mapping:
            # normalize mapping keys to lowercase for robust matching
            mp = {str(k).strip().lower(): v for k, v in mapping.items() if v}
        updated = 0
        for event_id, concat_names in rows:
            tag_set = set()
            if concat_names:
                for name in concat_names.split('\u0001'):
                    if name:
                        tag_set.add(name.strip().lower())
            chosen = None
            # 1) mapping-based majority vote
            if mp and tag_set:
                counts: Dict[str, int] = {}
                for tname in tag_set:
                    sector = mp.get(tname)
                    if sector:
                        counts[sector] = counts.get(sector, 0) + 1
                if counts:
                    # choose sector with max count; on tie, keep arbitrary stable order
                    chosen = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            # 2) fallback to priority list presence
            if chosen is None:
                for p_l, p in zip(prios_l, prios):
                    if p_l in tag_set:
                        chosen = p
                        break
            if chosen is None:
                # Default to 'World' to avoid unlabeled ('Other') buckets when mapping is intended to be exhaustive
                chosen = 'World'
            conn.execute("UPDATE events SET prime_label = ? WHERE id = ?", (chosen, event_id))
            updated += 1
        conn.commit()
        return updated
    finally:
        conn.close()


def save_positions(rows: Iterable[Dict[str, Any]], user: Optional[str] = None, db_url: str = "sqlite:///data/polymarket.db") -> int:
    """Upsert a batch of position rows (from /positions?user=...) into positions table.

    - Primary key is (user, asset)
    - Backfills event_id from events.slug when possible
    - Normalizes booleans to 0/1 and sets last_updated to now
    """
    db_path = db_url.replace('sqlite:///','')
    os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        count = 0
        now_iso = _now_iso()

        for r in rows or []:
            if not isinstance(r, dict):
                continue

            proxy_wallet = user or r.get('proxyWallet') or r.get('user')
            asset = r.get('asset')
            if not proxy_wallet or not asset:
                continue

            condition_id = r.get('conditionId') or r.get('condition_id')
            event_slug = r.get('eventSlug') or r.get('slug')
            outcome = r.get('outcome')
            outcome_index = r.get('outcomeIndex')

            # numeric normalizations
            def _f(key):
                v = r.get(key)
                try:
                    return float(v) if v is not None else None
                except Exception:
                    return None

            size = _f('size')
            avg_price = _f('avgPrice')
            total_bought = _f('totalBought')
            current_value = _f('currentValue')
            cur_price = _f('curPrice')
            cash_pnl = _f('cashPnl')
            percent_pnl = _f('percentPnl')
            realized_pnl = _f('realizedPnl')
            percent_realized_pnl = _f('percentRealizedPnl')
            end_date = r.get('endDate')

            def _b(val):
                if val is None:
                    return None
                return 1 if bool(val) else 0

            redeemable = _b(r.get('redeemable'))
            mergeable = _b(r.get('mergeable'))
            negative_risk = _b(r.get('negativeRisk'))

            # Backfill event_id by slug if we have one
            event_id = None
            if event_slug:
                row = cur.execute("SELECT id FROM events WHERE slug = ? LIMIT 1", (event_slug,)).fetchone()
                if row:
                    event_id = row[0]

            cur.execute(
                """
                INSERT INTO positions(
                  user, asset, condition_id, event_slug, event_id,
                  outcome, outcome_index, size, avg_price, total_bought,
                  current_value, cur_price, cash_pnl, percent_pnl, realized_pnl, percent_realized_pnl,
                  end_date, redeemable, mergeable, negative_risk, last_updated
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user, asset) DO UPDATE SET
                  condition_id = COALESCE(excluded.condition_id, positions.condition_id),
                  event_slug   = COALESCE(excluded.event_slug, positions.event_slug),
                  event_id     = COALESCE(excluded.event_id, positions.event_id),
                  outcome      = COALESCE(excluded.outcome, positions.outcome),
                  outcome_index= COALESCE(excluded.outcome_index, positions.outcome_index),
                  size         = COALESCE(excluded.size, positions.size),
                  avg_price    = COALESCE(excluded.avg_price, positions.avg_price),
                  total_bought = COALESCE(excluded.total_bought, positions.total_bought),
                  current_value= COALESCE(excluded.current_value, positions.current_value),
                  cur_price    = COALESCE(excluded.cur_price, positions.cur_price),
                  cash_pnl     = COALESCE(excluded.cash_pnl, positions.cash_pnl),
                  percent_pnl  = COALESCE(excluded.percent_pnl, positions.percent_pnl),
                  realized_pnl = COALESCE(excluded.realized_pnl, positions.realized_pnl),
                  percent_realized_pnl = COALESCE(excluded.percent_realized_pnl, positions.percent_realized_pnl),
                  end_date     = COALESCE(excluded.end_date, positions.end_date),
                  redeemable   = COALESCE(excluded.redeemable, positions.redeemable),
                  mergeable    = COALESCE(excluded.mergeable, positions.mergeable),
                  negative_risk= COALESCE(excluded.negative_risk, positions.negative_risk),
                  last_updated = excluded.last_updated
                """,
                (
                    proxy_wallet, asset, condition_id, event_slug, event_id,
                    outcome, outcome_index, size, avg_price, total_bought,
                    current_value, cur_price, cash_pnl, percent_pnl, realized_pnl, percent_realized_pnl,
                    end_date, redeemable, mergeable, negative_risk, now_iso,
                ),
            )
            count += 1

        conn.commit()
        return count
    finally:
        conn.close()


def _deterministic_trade_id(transaction_hash: Optional[str], proxy_wallet: Optional[str], asset: Optional[str], outcome_index: Optional[int]) -> str:
    base = f"{transaction_hash or ''}:{proxy_wallet or ''}:{asset or ''}:{'' if outcome_index is None else outcome_index}"
    return hashlib.sha1(base.encode('utf-8')).hexdigest()

def save_trades(
    trades: Iterable[Dict[str, Any]],
    default_market_id: Optional[str] = None,
    default_event_id: Optional[str] = None,
    db_url: str = "sqlite:///data/polymarket.db",
) -> int:
    """Upsert a batch of trades and update traders.
    - Fills trades table with proper link fields (market_id, event_id, event_slug).
    - If event_id is missing but event_slug matches an existing event, it is backfilled.
    - Ensures a traders row exists/updated for each proxy_wallet with first/last seen.
    - Optionally ensures a markets row exists to link market_id→event_id (slug/title left NULL if unknown).
    Returns the number of rows processed.
    """
    db_path = db_url.replace('sqlite:///','')
    os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        count = 0
        for t in trades or []:
            if not isinstance(t, dict):
                continue
            tx_hash = t.get('transactionHash') or t.get('transaction_hash')
            proxy_wallet = t.get('proxyWallet') or t.get('proxy_wallet')
            asset = t.get('asset')
            outcome_index = t.get('outcomeIndex')
            trade_id = _deterministic_trade_id(tx_hash, proxy_wallet, asset, outcome_index)
            market_id = str(t.get('market_id') or t.get('market') or default_market_id or '') or None
            event_id = str(t.get('event_id') or t.get('eventId') or default_event_id or '') or None
            event_slug = t.get('eventSlug') or t.get('event_slug') or t.get('slug')
            # Backfill event_id from slug if missing
            if (not event_id) and event_slug:
                row = cur.execute("SELECT id FROM events WHERE slug = ? LIMIT 1", (event_slug,)).fetchone()
                if row:
                    event_id = row[0]
            condition_id = t.get('conditionId') or t.get('condition_id')
            outcome = t.get('outcome')
            side = t.get('side')
            # numeric fields
            try:
                size = float(t.get('size')) if t.get('size') is not None else None
            except Exception:
                size = None
            try:
                price = float(t.get('price')) if t.get('price') is not None else None
            except Exception:
                price = None
            try:
                ts = int(t.get('timestamp')) if t.get('timestamp') is not None else None
            except Exception:
                ts = None
            name = t.get('name')
            pseudonym = t.get('pseudonym')
            bio = t.get('bio')
            # Upsert trade row
            cur.execute(
                """
                INSERT INTO trades(
                    trade_id, transaction_hash, proxy_wallet, asset, condition_id,
                    market_id, event_id, event_slug, outcome, outcome_index, side,
                    size, price, timestamp, name, pseudonym
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_id) DO UPDATE SET
                    transaction_hash = excluded.transaction_hash,
                    proxy_wallet     = excluded.proxy_wallet,
                    asset            = COALESCE(excluded.asset, trades.asset),
                    condition_id     = COALESCE(excluded.condition_id, trades.condition_id),
                    market_id        = COALESCE(excluded.market_id, trades.market_id),
                    event_id         = COALESCE(excluded.event_id, trades.event_id),
                    event_slug       = COALESCE(excluded.event_slug, trades.event_slug),
                    outcome          = COALESCE(excluded.outcome, trades.outcome),
                    outcome_index    = COALESCE(excluded.outcome_index, trades.outcome_index),
                    side             = COALESCE(excluded.side, trades.side),
                    size             = COALESCE(excluded.size, trades.size),
                    price            = COALESCE(excluded.price, trades.price),
                    timestamp        = COALESCE(excluded.timestamp, trades.timestamp),
                    name             = COALESCE(excluded.name, trades.name),
                    pseudonym        = COALESCE(excluded.pseudonym, trades.pseudonym)
                """,
                (
                    trade_id, tx_hash, proxy_wallet, asset, condition_id,
                    market_id, event_id, event_slug, outcome, outcome_index, side,
                    size, price, ts, name, pseudonym,
                ),
            )
            # Upsert trader identity with first/last seen
            if proxy_wallet:
                cur.execute(
                    """
                    INSERT INTO traders(proxy_wallet, name, pseudonym, bio, first_seen_ts, last_seen_ts)
                    VALUES(?, ?, ?, ?, ?, ?)
                    ON CONFLICT(proxy_wallet) DO UPDATE SET
                        name          = COALESCE(excluded.name, traders.name),
                        pseudonym     = COALESCE(excluded.pseudonym, traders.pseudonym),
                        bio           = COALESCE(excluded.bio, traders.bio),
                        first_seen_ts = CASE
                            WHEN traders.first_seen_ts IS NULL THEN excluded.first_seen_ts
                            WHEN excluded.first_seen_ts IS NULL THEN traders.first_seen_ts
                            ELSE MIN(traders.first_seen_ts, excluded.first_seen_ts)
                        END,
                        last_seen_ts  = CASE
                            WHEN traders.last_seen_ts IS NULL THEN excluded.last_seen_ts
                            WHEN excluded.last_seen_ts IS NULL THEN traders.last_seen_ts
                            ELSE MAX(traders.last_seen_ts, excluded.last_seen_ts)
                        END
                    """,
                    (proxy_wallet, name, pseudonym, bio, ts, ts),
                )
            # Optionally ensure markets row exists to bind market_id to event_id
            if market_id:
                cur.execute(
                    """
                    INSERT INTO markets(market_id, event_id, slug, title)
                    VALUES(?, ?, NULL, NULL)
                    ON CONFLICT(market_id) DO UPDATE SET
                        event_id = COALESCE(excluded.event_id, markets.event_id)
                    """,
                    (market_id, event_id),
                )
            count += 1
        conn.commit()
        return count
    finally:
        conn.close()
