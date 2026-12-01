"""Venue price board, router step 1 (`docs/router-design.md`): read-only, no trading.

    python venues_once.py --out STORE --site SITE

After each publish, prices every BTC and ETH Saloon answer that Polymarket also asks about on the
same date on both venues (`derive/venues.py`), appends the rows to `venues/rows-YYYY-MM.jsonl` on
the data branch (once per Saloon price slot) and writes `venues.json` (the latest slot and the
last 7 days per coin) to the app files. Nothing in the app reads it yet.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx

from derive import venues

GAMMA = "https://gamma-api.polymarket.com/events"
UA = {"User-Agent": "cowboy-venues/1"}


def fetch_events(boards: list[dict], client: httpx.Client) -> dict[tuple[str, str], dict]:
    """Polymarket's daily event for each Saloon date of each coin, parsed; missing ones are skipped."""
    out = {}
    for board in boards:
        for date in board.get("dates") or []:
            slug = venues.polymarket_slug(board["und"], date["expiry"])
            if not slug:
                continue
            try:
                r = client.get(GAMMA, params={"slug": slug}, headers=UA, timeout=20)
                r.raise_for_status()
                found = r.json()
            except (httpx.HTTPError, ValueError):
                continue
            if found and not found[0].get("closed"):
                out[(board["und"], date["expiry"])] = venues.parse_event(found[0])
    return out


def read_rows(folder: Path) -> list[dict]:
    rows = []
    for p in sorted(folder.glob("rows-*.jsonl"))[-2:]:  # this month and last cover 7 days
        for line in p.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def run(out: Path, site: Path, now: float | None = None, client: httpx.Client | None = None) -> dict:
    now = time.time() if now is None else now
    boards = []
    for und in venues.COINS:
        p = site / "questions" / f"{und}.json"
        if p.exists():
            boards.append(json.loads(p.read_text()))
    folder = out / "venues"
    folder.mkdir(parents=True, exist_ok=True)
    state_p = folder / "state.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {}
    fresh = [b for b in boards if b.get("prices_ts") and b["prices_ts"] != state.get(b["und"])]
    rows = []
    if fresh:
        own = client is None
        client = client or httpx.Client(follow_redirects=True)
        try:
            events = fetch_events(fresh, client)
        finally:
            if own:
                client.close()
        for b in fresh:
            rows += venues.compare(b, {e: ev for (u, e), ev in events.items() if u == b["und"]})
            state[b["und"]] = b["prices_ts"]
        if rows:
            month = time.strftime("%Y-%m", time.gmtime(now))
            with (folder / f"rows-{month}.jsonl").open("a") as f:
                for r in rows:
                    f.write(json.dumps(r, sort_keys=True) + "\n")
        state_p.write_text(json.dumps(state, sort_keys=True))
    history = read_rows(folder)
    latest = {}
    for r in history:
        if r["ts"] >= latest.get(r["und"], 0):
            latest[r["und"]] = r["ts"]
    doc = {"generated_at": int(now), "budget": venues.BUDGET,
           "venues": {"derive": "live", "polymarket": "live", "hip4": "not tracked yet"},
           "latest": [r for r in history if r["ts"] == latest.get(r["und"])],
           "last_7d": venues.summarise(history, now)}
    (site / "venues.json").write_text(json.dumps(doc, separators=(",", ":")))
    return {"compared": len(rows), "coins": sorted(latest)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--site", required=True, type=Path)
    a = ap.parse_args()
    print(run(a.out, a.site))


if __name__ == "__main__":
    main()
