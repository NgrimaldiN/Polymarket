import os
import sys
import csv
import json

# Allow importing the local package in src/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import requests  # noqa: E402


def main() -> None:
    url = "https://gamma-api.polymarket.com/tags"
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    data = resp.json() or []
    if not isinstance(data, list):
        data = [data]

    os.makedirs('data', exist_ok=True)
    json_path = os.path.join('data', 'tags.json')
    csv_path = os.path.join('data', 'tags.csv')

    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    # Write a simple CSV with id, name, slug
    with open(csv_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(["id", "name", "slug"])  # add more fields if needed later
        for t in data:
            writer.writerow([t.get('id'), t.get('name') or t.get('label'), t.get('slug')])

    print(f"Saved {len(data)} tags to {json_path} and {csv_path}")


if __name__ == "__main__":
    main()

