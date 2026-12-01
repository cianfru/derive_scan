"""Venue price board (router step 1, `docs/router-design.md`): the same view priced on each venue.

Pure functions only: no network, no file IO. `venues_once.py` feeds them the published Saloon
files and Polymarket's daily price questions, and stores what they return.

For every Saloon answer on BTC or ETH whose level Polymarket also asks about on the same date,
both venues are priced for the same all-in budget (fees included) and measured against their
own fair value: Derive against its mark for the package, Polymarket against its midpoint.
The share of the money paid above fair value is the cost of the trade; the lower share is the
cheaper venue. The two products are not identical (Derive pays in part across its zone and
settles at 08:00 UTC on its index; Polymarket pays all or nothing on Binance at noon New York
time), so the board compares what each venue charges, not what each pays.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

BUDGET = 100.0
COINS = {"BTC": "bitcoin", "ETH": "ethereum"}
# Only answers whose fair value sits between these bounds are compared: near 0 or 1 the share
# above fair is dominated by rounding to the tick (the same rule as docs/polymarket-comparison.md).
FAIR_MIN, FAIR_MAX = 0.05, 0.95
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def polymarket_slug(und: str, expiry: str) -> str | None:
    """Polymarket's daily "<Coin> above ___ on <Month> <D>?" event for a Derive expiry (YYYYMMDD)."""
    name = COINS.get(und)
    if not name or len(expiry) != 8:
        return None
    d = dt.date(int(expiry[:4]), int(expiry[4:6]), int(expiry[6:]))
    return f"{name}-above-on-{MONTHS[d.month - 1]}-{d.day}-{d.year}"


def parse_event(event: dict) -> dict:
    """{strike: market} for an event's open markets, with best bid and ask and the fee schedule."""
    out = {}
    for m in event.get("markets") or []:
        k = _f(str(m.get("groupItemTitle") or "").replace(",", "").replace("$", ""))
        bid, ask = _f(m.get("bestBid")), _f(m.get("bestAsk"))
        if k is None or bid is None or ask is None or not m.get("acceptingOrders") or m.get("closed"):
            continue
        if not (0 < bid <= ask < 1):
            continue
        fees = m.get("feeSchedule") or {}
        on = bool(m.get("feesEnabled"))
        out[k] = {"bid": bid, "ask": ask, "slug": m.get("slug"),
                  "fee_rate": (_f(fees.get("rate")) or 0.0) if on else 0.0,
                  "fee_exp": _f(fees.get("exponent")) or 1.0,
                  "liquidity": _f(m.get("liquidityNum")), "end": m.get("endDate")}
    return out


def derive_cost(level: dict, side: str, board: dict, budget: float = BUDGET) -> dict | None:
    """What `budget` dollars, Derive's fees included, buys of a Saloon answer (as `budgetTicket` does)."""
    s = level.get(side) or {}
    legs, buy = s.get("legs"), _f(s.get("buy"))
    fair_yes = _f(level.get("fair"))
    lo, hi = _f(level.get("lo")), _f(level.get("hi"))
    spec, index = board.get("spec") or {}, _f(board.get("index"))
    if s.get("state") != "open" or not legs or buy is None or fair_yes is None or not lo or not hi or not index:
        return None
    w = hi - lo
    net = sum(p if act == "buy" else -p for _, act, p in legs)
    if not (net > 0 and w > 0):
        return None
    base = len(legs) * (spec.get("base") or 0)
    per = sum(min((spec.get("taker") or 0) * index, (spec.get("cap") or 0) * p) for _, _, p in legs)
    contracts = max(0.0, budget - base) / (net + per)
    payout = contracts * w
    if payout <= 0:
        return None
    cost = budget / payout  # all-in dollars per $1 of most it pays
    fair = fair_yes if side == "yes" else 1 - fair_yes
    return {"cost": cost, "fair": fair, "over": (cost - fair) / cost, "size": _f(s.get("size")),
            "zone": [lo, hi]}


def polymarket_cost(market: dict, side: str, budget: float = BUDGET) -> dict | None:
    """What `budget` dollars buy of a Polymarket question at the best ask, its taker fee included."""
    bid, ask = market["bid"], market["ask"]
    p = ask if side == "yes" else 1 - bid  # No's ask is 1 minus Yes's bid
    if not 0 < p < 1:
        return None
    fee = market["fee_rate"] * (p * (1 - p)) ** market["fee_exp"]
    cost = p + fee
    mid = (bid + ask) / 2
    fair = mid if side == "yes" else 1 - mid
    return {"cost": cost, "fair": fair, "over": (cost - fair) / cost, "ask": p,
            "fee": fee, "liquidity": market.get("liquidity"), "slug": market.get("slug")}


def _hours(expiry: str, end: str | None) -> float | None:
    """Hours from Derive's 08:00 UTC settlement to Polymarket's close."""
    if not end:
        return None
    try:
        t = dt.datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return None
    d = dt.datetime(int(expiry[:4]), int(expiry[4:6]), int(expiry[6:]), 8, tzinfo=dt.timezone.utc)
    return round((t - d).total_seconds() / 3600, 2)


def compare(board: dict, events: dict[str, dict]) -> list[dict]:
    """One row per answer priced on both venues. `events` maps a Derive expiry to its parsed event.
    Where Derive offers the same level in two zones, the cheaper one stands for Derive, as a router
    would pick it."""
    und, best = board.get("und"), {}
    for date in board.get("dates") or []:
        pm = events.get(date.get("expiry"))
        if not pm:
            continue
        for level in date.get("levels") or []:
            k = _f(level.get("k"))
            market = pm.get(k) if k is not None else None
            if market is None:
                continue
            for side in ("yes", "no"):
                d, p = derive_cost(level, side, board), polymarket_cost(market, side)
                if d is None or p is None or not (FAIR_MIN <= d["fair"] <= FAIR_MAX):
                    continue
                key = (date["expiry"], k, side)
                if key in best and best[key]["derive"]["over"] <= d["over"]:
                    continue
                best[key] = {"ts": board.get("prices_ts"), "und": und, "expiry": date["expiry"], "k": k,
                             "side": side, "derive": _round(d), "polymarket": _round(p),
                             "cheaper": "derive" if d["over"] < p["over"] else "polymarket",
                             "settle_gap_h": _hours(date["expiry"], market.get("end"))}
    return list(best.values())


def _round(x: dict) -> dict:
    return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in x.items()}


def summarise(rows: list[dict], now: float, days: int = 7) -> dict:
    """Per coin over the last `days`: answers compared, how often each venue cost less, median cost above fair."""
    since = now - days * 86400
    out = {}
    for und in sorted({r["und"] for r in rows}):
        rs = [r for r in rows if r["und"] == und and (r.get("ts") or 0) >= since]
        if not rs:
            continue
        out[und] = {"n": len(rs), "slots": len({r["ts"] for r in rs}),
                    "polymarket_cheaper": round(sum(r["cheaper"] == "polymarket" for r in rs) / len(rs), 3),
                    "median_over": {"derive": round(statistics.median(r["derive"]["over"] for r in rs), 4),
                                    "polymarket": round(statistics.median(r["polymarket"]["over"] for r in rs), 4)}}
    return out
