import time
import requests
from typing import Any, Dict, List


def get_event_by_slug(slug: str) -> Dict[str, Any]:
    return requests.get(
        f"https://gamma-api.polymarket.com/events/slug/{slug}", timeout=15
    ).json()


def get_closed_positions(user: str, *, timeout: int = 20, retries: int = 3, backoff: float = 0.5) -> List[Dict[str, Any]]:
    """Fetch realized (closed) positions for a user with simple retries.

    Retries transient failures (e.g., 408/5xx) up to `retries` with incremental backoff.
    """
    url = "https://data-api.polymarket.com/closed-positions"
    attempts = 0
    while True:
        attempts += 1
        try:
            response = requests.get(url, params={"user": user}, timeout=timeout)
            response.raise_for_status()
            data = response.json() or []
            return data if isinstance(data, list) else [data]
        except requests.RequestException:
            if attempts >= retries:
                raise
            time.sleep(backoff * attempts)


def get_tags_by_eventSlug(slug: str) -> List[str]:
    event = get_event_by_slug(slug)
    tags = event.get('tags', [])
    tags_label = [tag.get('label') for tag in tags if isinstance(tag, dict) and tag.get('label')]
    return tags_label


def get_events_by_tag(tag_id_or_slug: str) -> Any:
    """Fetch events for a tag, accepting either a numeric id or a slug.

    Returns either a tag payload (dict with `events`) or a plain list of events,
    depending on upstream response. The caller handles both shapes.
    """
    # If it's numeric, try tag-by-id endpoint first for richer payload
    if str(tag_id_or_slug).isdigit():
        tid = str(tag_id_or_slug)
        # Prefer /tags/{id} which usually includes tag info + events
        resp = requests.get(f"https://gamma-api.polymarket.com/tags/{tid}", timeout=20)
        if resp.status_code == 200:
            return resp.json()
        # Fallback to /events?tag_id=... which returns just a list of events
        resp = requests.get("https://gamma-api.polymarket.com/events", params={"tag_id": tid}, timeout=20)
        resp.raise_for_status()
        return resp.json()

    # Otherwise, resolve slug → id by fetching tags list once and matching slug/name
    # Fetch all tags (lightweight) and find a match
    tags_resp = requests.get("https://gamma-api.polymarket.com/tags", timeout=20)
    tags_resp.raise_for_status()
    tags = tags_resp.json() or []
    slug_l = str(tag_id_or_slug).strip().lower()
    match = None
    for t in tags if isinstance(tags, list) else []:
        t_slug = str(t.get("slug") or "").lower()
        t_name = str(t.get("name") or t.get("label") or "").lower()
        if slug_l in (t_slug, t_name):
            match = t
            break
    if not match:
        raise ValueError(f"Tag not found for slug/name: {tag_id_or_slug}")

    tid = str(match.get("id"))
    # Prefer /tags/{id}
    resp = requests.get(f"https://gamma-api.polymarket.com/tags/{tid}", timeout=20)
    if resp.status_code == 200:
        return resp.json()
    # Fallback to /events?tag_id=...
    resp = requests.get("https://gamma-api.polymarket.com/events", params={"tag_id": tid}, timeout=20)
    resp.raise_for_status()
    return resp.json()


def get_trades_from_market(eventId: str, marketId: str, *, limit: int = 1000, timeout: int = 20, max_pages: int | None = None, sleep: float = 0.0) -> List[Dict[str, Any]]:
    """Fetch all trades for a given (eventId, marketId) with pagination.

    - Adds timeout and raises on HTTP errors for robustness.
    - Paginates using limit/offset until a short page is returned or max_pages reached.
    """
    url = "https://data-api.polymarket.com/trades"
    all_rows: List[Dict[str, Any]] = []
    offset = 0
    page = 0
    # The API effectively caps page size at ~500; clamp to avoid premature stop
    page_size = min(max(1, limit), 500)

    while True:
        page += 1
        params = {"market": marketId, "eventId": eventId, "limit": page_size, "offset": offset}
        # simple retry for transient network issues
        attempts = 0
        while True:
            attempts += 1
            try:
                resp = requests.get(url, params=params, timeout=timeout)
                resp.raise_for_status()
                rows = resp.json() or []
                if not isinstance(rows, list):
                    rows = [rows]
                break
            except requests.RequestException:
                if attempts >= 3:
                    raise
                time.sleep(0.5 * attempts)

        n = len(rows)
        all_rows.extend(rows)
        if n == 0:
            break
        if max_pages is not None and page >= max_pages:
            break
        offset += n
        # If the API returned fewer than requested, we've likely reached the end
        if n < page_size:
            break
        if sleep:
            time.sleep(sleep)

    return all_rows


def get_trades_by_user(user: str, *, limit: int = 1000, timeout: int = 20, max_pages: int | None = None, sleep: float = 0.0, taker_only: bool | None = None) -> List[Dict[str, Any]]:
    """Fetch all trades for a given user wallet with pagination.

    - Optional taker_only toggles the 'takerOnly' query param if set.
    - Paginates using limit/offset, with timeout and basic retries.
    """
    url = "https://data-api.polymarket.com/trades"
    all_rows: List[Dict[str, Any]] = []
    offset = 0
    page = 0
    page_size = min(max(1, limit), 500)

    while True:
        page += 1
        params: Dict[str, Any] = {"user": user, "limit": page_size, "offset": offset}
        if taker_only is not None:
            params["takerOnly"] = "true" if taker_only else "false"

        attempts = 0
        while True:
            attempts += 1
            try:
                resp = requests.get(url, params=params, timeout=timeout)
                resp.raise_for_status()
                rows = resp.json() or []
                if not isinstance(rows, list):
                    rows = [rows]
                break
            except requests.RequestException:
                if attempts >= 3:
                    raise
                time.sleep(0.5 * attempts)

        n = len(rows)
        all_rows.extend(rows)
        if n == 0:
            break
        if max_pages is not None and page >= max_pages:
            break
        offset += n
        if n < page_size:
            break
        if sleep:
            time.sleep(sleep)

    return all_rows


def get_positions_by_user(user: str, *, timeout: int = 20) -> List[Dict[str, Any]]:
    """Fetch the current positions snapshot for a user (contains PnL fields)."""
    url = "https://data-api.polymarket.com/positions"
    resp = requests.get(url, params={"user": user}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json() or []
    return data if isinstance(data, list) else [data]
