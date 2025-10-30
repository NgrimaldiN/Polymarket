import os
import sys
import argparse

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import json
from polymarket.db import init_db, assign_prime_labels


DEFAULT_PRIORITIES = [
    "Politics", "Sports", "Crypto", "Earnings", "Geopolitics",
    "Tech", "Culture", "World", "Economy", "Trump", "Elections", "Mentions",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Assign prime labels to events based on tag names")
    parser.add_argument(
        "--priorities",
        help="Comma-separated priority list (defaults to provided categories)",
    )
    parser.add_argument(
        "--mapping",
        help="Path to JSON file mapping tag names/slugs to canonical sectors",
    )
    args = parser.parse_args()

    priorities = DEFAULT_PRIORITIES
    if args.priorities:
        priorities = [p.strip() for p in args.priorities.split(',') if p.strip()]

    init_db()
    mapping = None
    if args.mapping and os.path.exists(args.mapping):
        with open(args.mapping, 'r', encoding='utf-8') as f:
            mapping = json.load(f)
    n = assign_prime_labels(priorities, mapping=mapping)
    print(f"Assigned prime_label for {n} events")


if __name__ == "__main__":
    main()
