"""Venue price board (router step 1): matching a Saloon answer to Polymarket's same-day question,
the all-in cost of each for $100, the cheaper venue, and the job's files. Shapes copied from the
published questions/BTC.json and Polymarket's gamma events on 1 December 2026."""
import json

import httpx
import pytest

import venues_once
from derive import venues as V

SPEC = {"tick": 1.0, "min": 0.01, "step": 1e-05, "taker": 0.0003, "base": 0.5, "cap": 0.125}


def board(ts=1796112900):
    level = {"id": "BTC-20261202-A-58000-62000", "k": 60000.0, "lo": 58000.0, "hi": 62000.0, "fair": 0.6232,
             "state": "open",
             "yes": {"state": "open", "buy": 0.6431, "sell": 0.61, "size": 300.0, "form": "debit",
                     "legs": [["BTC-20261202-58000-C", "buy", 3104.0], ["BTC-20261202-62000-C", "sell", 532.0]]},
             "no": {"state": "open", "buy": 0.3818, "sell": 0.36, "size": 300.0, "form": "debit",
                    "legs": [["BTC-20261202-62000-P", "buy", 1950.0], ["BTC-20261202-58000-P", "sell", 423.0]]}}
    tail = {"k": 70000.0, "lo": 68000.0, "hi": 72000.0, "fair": 0.01, "yes": {"state": "no_quote"}, "no": {"state": "no_quote"}}
    return {"und": "BTC", "prices_ts": ts, "index": 60573.8, "spec": SPEC,
            "dates": [{"expiry": "20261202", "levels": [level, tail]}]}


def event(closed=False):
    def m(k, bid, ask):
        return {"groupItemTitle": f"{k:,}", "bestBid": bid, "bestAsk": ask, "acceptingOrders": True,
                "closed": False, "slug": f"bitcoin-above-{k // 1000}k-on-december-2-2026",
                "feesEnabled": True, "feeSchedule": {"rate": 0.01, "exponent": 1, "takerOnly": True},
                "liquidityNum": 54458.35, "endDate": "2026-12-02T17:00:00Z"}
    return {"closed": closed, "markets": [m(60000, 0.65, 0.66), m(70000, 0.002, 0.004),
                                          {**m(62000, 0.21, 0.22), "acceptingOrders": False}]}


def test_slug_for_a_derive_expiry():
    assert V.polymarket_slug("BTC", "20261202") == "bitcoin-above-on-december-2-2026"
    assert V.polymarket_slug("ETH", "20270115") == "ethereum-above-on-january-15-2027"
    assert V.polymarket_slug("SOL", "20261202") is None


def test_parse_event_keeps_open_quoted_markets():
    pm = V.parse_event(event())
    assert set(pm) == {60000.0, 70000.0}
    assert pm[60000.0]["fee_rate"] == 0.01 and pm[60000.0]["ask"] == 0.66


def test_derive_cost_matches_the_budget_convention():
    b = board()
    d = V.derive_cost(b["dates"][0]["levels"][0], "yes", b)
    # $100 less two $0.50 base fees, over net 2572 + per-contract fees min(0.0003 x index, 0.125 x price) per leg.
    per = min(0.0003 * 60573.8, 0.125 * 3104) + min(0.0003 * 60573.8, 0.125 * 532)
    contracts = 99.0 / (2572 + per)
    assert d["cost"] == pytest.approx(100 / (contracts * 4000))
    assert d["over"] == pytest.approx((d["cost"] - 0.6232) / d["cost"])
    assert V.derive_cost(b["dates"][0]["levels"][1], "yes", b) is None


def test_polymarket_cost_takes_the_ask_and_the_fee():
    m = V.parse_event(event())[60000.0]
    yes, no = V.polymarket_cost(m, "yes"), V.polymarket_cost(m, "no")
    assert yes["cost"] == pytest.approx(0.66 + 0.01 * 0.66 * 0.34)
    assert yes["fair"] == pytest.approx(0.655)
    assert no["ask"] == pytest.approx(0.35) and no["fair"] == pytest.approx(0.345)


def test_compare_names_the_cheaper_venue_and_skips_extremes():
    rows = V.compare(board(), {"20261202": V.parse_event(event())})
    assert [(r["k"], r["side"]) for r in rows] == [(60000.0, "yes"), (60000.0, "no")]
    for r in rows:
        want = "derive" if r["derive"]["over"] < r["polymarket"]["over"] else "polymarket"
        assert r["cheaper"] == want
        assert r["settle_gap_h"] == 9.0


def test_compare_keeps_the_cheaper_derive_zone_for_one_level():
    b = board()
    wide = json.loads(json.dumps(b["dates"][0]["levels"][0]))
    wide["yes"]["buy"], wide["yes"]["legs"][1][2] = 0.70, 300.0  # dearer: pays more net for the same level
    b["dates"][0]["levels"].append(wide)
    rows = V.compare(b, {"20261202": V.parse_event(event())})
    yes = [r for r in rows if r["side"] == "yes"]
    assert len(yes) == 1
    assert yes[0]["derive"]["over"] == pytest.approx(V.derive_cost(b["dates"][0]["levels"][0], "yes", b)["over"], abs=1e-5)


def test_summarise_last_seven_days():
    rows = V.compare(board(), {"20261202": V.parse_event(event())})
    old = [{**r, "ts": 1} for r in rows]
    s = V.summarise(rows + old, now=1796112900 + 60)
    assert s["BTC"]["n"] == 2 and s["BTC"]["slots"] == 1


def test_job_writes_rows_once_per_slot_and_the_app_file(tmp_path):
    site, out = tmp_path / "site", tmp_path / "store"
    (site / "questions").mkdir(parents=True)
    (site / "questions" / "BTC.json").write_text(json.dumps(board()))
    calls = []

    def handler(req):
        calls.append(req.url.params["slug"])
        return httpx.Response(200, json=[event()])
    client = httpx.Client(transport=httpx.MockTransport(handler))
    first = venues_once.run(out, site, now=1796113000, client=client)
    assert first == {"compared": 2, "coins": ["BTC"]}
    assert calls == ["bitcoin-above-on-december-2-2026"]
    again = venues_once.run(out, site, now=1796113300, client=client)  # same prices: nothing new, no calls
    assert again["compared"] == 0 and len(calls) == 1
    lines = (out / "venues" / "rows-2026-12.jsonl").read_text().splitlines()
    assert len(lines) == 2
    doc = json.loads((site / "venues.json").read_text())
    assert len(doc["latest"]) == 2 and doc["last_7d"]["BTC"]["n"] == 2
    assert doc["venues"]["hip4"] == "not tracked yet"


def test_job_skips_a_closed_or_missing_event(tmp_path):
    site, out = tmp_path / "site", tmp_path / "store"
    (site / "questions").mkdir(parents=True)
    (site / "questions" / "BTC.json").write_text(json.dumps(board()))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[event(closed=True)])))
    assert venues_once.run(out, site, now=1796113000, client=client)["compared"] == 0
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    (out / "venues" / "state.json").unlink()
    assert venues_once.run(out, site, now=1796113000, client=client)["compared"] == 0
    assert json.loads((site / "venues.json").read_text())["latest"] == []
