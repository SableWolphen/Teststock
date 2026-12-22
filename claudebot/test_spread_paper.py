"""GitHub spread paper desk: finds a $1-wide pair even when the nearest expiry has only $5 strikes. Run: python claudebot/test_spread_paper.py"""
import json, os, sys
from datetime import date, datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spread_paper_gh as m
from zoneinfo import ZoneInfo

cfg = json.load(open(os.path.join(m.HERE, "options_config.json"))); cfg["underlyings"] = ["SPY"]; e, x, r = cfg["entry"], cfg["exit"], {}
now = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc); today = date(2026, 12, 21); PX = 710.0
def sn(k): b = round(2.0 - (690 - k) * 0.2, 2); return {"latestQuote": {"bp": b, "ap": b + 0.02}, "greeks": {"delta": -0.20 + (690 - k) * 0.01}}
five = {f"SPY270106P{k * 1000:08d}": sn(k) for k in (680, 685, 690)}; ones = {f"SPY270108P{k * 1000:08d}": sn(k) for k in range(686, 691)}
def run(chain, px=PX):
    st, ev = {"open": {}, "trades": []}, []
    cache = {"daily": {"SPY": [{"c": 700}] * 60}, "lastq": {"SPY": {"p": px}}, ("chain", "SPY"): chain}
    m.run_variant(st, "spreads", True, cfg, e, x, r, 0.2, now, now.astimezone(ZoneInfo("America/Chicago")), today, today.isoformat(), 600, "2026-12-21T16:00:00Z", ev, cache)
    return st, ev
st, ev = run({**five, **ones}); p = st["open"]["SPY"]; assert p["expiration"] == "2027-01-08" and p["credit"] == 0.18, (p, ev)
st, ev = run(five); assert not st["open"] and "no $1-wide pair" in ev[0], ev
st, ev = run(ones, px=690); assert not st["open"] and "50-day" in ev[0], ev
# paging: both pages are read
pages = [{"snapshots": {"a": 1}, "next_page_token": "t"}, {"snapshots": {"b": 2}}]; m.get = lambda u: pages.pop(0)
assert m.snaps("SPY", today, e, PX) == {"a": 1, "b": 2}
print("spread paper desk ok")
