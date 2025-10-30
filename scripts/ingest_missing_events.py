import os
import sys

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from polymarket.db import (
    init_db,
    save_events,
    get_missing_event_slugs,
    backfill_event_ids,
)
from polymarket.api import get_event_by_slug


def main() -> None:
    init_db()

    slugs = get_missing_event_slugs()
    if not slugs:
        print("No missing event slugs found in trades or positions.")
        return

    saved = 0
    for slug in slugs:
        try:
            ev = get_event_by_slug(slug)
            if isinstance(ev, dict):
                # save_events expects a list of event dicts; tag=None avoids extra tag linking
                saved += save_events([ev], tag=None)
        except Exception as e:
            print(f"Failed to fetch/save event for slug {slug}: {e}")

    # Backfill event_id for trades and positions
    backfill_event_ids()

    print(f"Saved/updated {saved} events. Backfilled event_id in trades and positions.")


if __name__ == "__main__":
    main()

