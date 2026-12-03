# Polymarket

Python scripts that pull Polymarket events, trades and wallet positions into a local SQLite database, then flag wallets that trade mostly in one sector with a high win rate (possible insiders).

## Approach

- Data comes from Polymarket's public APIs: Gamma (`gamma-api.polymarket.com`) for events and tags, Data API (`data-api.polymarket.com`) for trades and positions. No API key needed.
- Seed events from one or more tags, fetch every trade on their markets, then fetch the trade history and closed positions of every wallet seen in those trades.
- Map each event to one "prime label" (Politics, Sports, Crypto, Economy, Trump, Elections, etc.) from its tags, using keyword buckets.
- For each wallet, compute realized PnL, number of positions and win rate per label.
- Flag wallets whose trades are concentrated in one label and who win often there.

## What's inside

- `src/polymarket/api.py`: API calls with pagination (500 rows per page) and simple retries.
- `src/polymarket/db.py`: SQLite schema (`tags`, `events`, `markets`, `trades`, `traders`, `positions`, ingestion checkpoints), upserts and prime-label assignment.
- `scripts/sync_all.py`: full pipeline. Events for the given tags, then market trades, then wallet trades and closed positions, then backfill of missing events.
- `scripts/build_tag_mapping.py`: writes `data/tag_sector_map.json`, a tag-to-sector map built from keywords.
- `scripts/assign_prime_labels.py`: sets `events.prime_label` from that map.
- `scripts/derive_metrics.py`: snapshot of PnL, average PnL and win rate per wallet and label (`user_label_metrics` table).
- `scripts/detect.py`: prints the top candidate wallets.
- `scripts/ingest_*.py`, `scripts/init_db.py`, `scripts/export_tags.py`: the individual steps, runnable on their own.
- `test.ipynb`: exploration of the API endpoints.

## Detection rule

`detect.py` keeps a wallet if, by default:

- at least 90% of its fills are in its main label (`--min-share 0.90`),
- its win rate in that label is at least 60% (`--min-winrate 0.60`),
- it has at least 5 closed positions there (`--min-positions 5`),
- its total realized PnL is positive.

Results are sorted by win rate, then number of positions, then PnL.

## Run it

Run everything from the repo root (paths like `data/polymarket.db` are relative).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
mkdir -p data

python scripts/init_db.py
python scripts/sync_all.py --tags 2 --sleep 0.2   # tag 2 = Politics
python scripts/build_tag_mapping.py
python scripts/assign_prime_labels.py --mapping data/tag_sector_map.json
python scripts/derive_metrics.py
python scripts/detect.py --exclude-other
```

`--tags` takes comma-separated tag ids (slugs are resolved only against the first page of `/tags`, so ids are safer). Use `--market-max-pages` and `--user-max-pages` to cap the download on a first run, and `--skip-fresh-hours` to skip markets and wallets synced recently.

## Limitations

- A high win rate in one sector is a heuristic signal, not proof of insider trading.
- Sector labels come from keyword matching on tags, so some events are mislabeled.
- Known issue (checked December 2026): `/tags/{id}` now returns the tag without its events, so tag seeding saves no events. `get_events_by_tag` should query `/events?tag_id=...` directly.
- Checkpoints are stored but not yet used to fetch only new trades. Each sync downloads full histories again.
