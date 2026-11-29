#!/usr/bin/env python3
"""Cheap-stock call paper desk: it only takes a call within 3% of the price for $50 or less, only on
stocks priced $25 or less, and only ever writes paper records. Made-up quotes, no network."""
import importlib.util, os
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sp = importlib.util.spec_from_file_location("cheapstock_paper", os.path.join(HERE, "cheapstock_paper.py"))
m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
today = date(2026, 11, 11); e30 = today + timedelta(days=30)
occ = lambda sym, k: f"{sym}{e30.strftime('%y%m%d')}C{int(round(k * 1000)):08d}"
QUOTES = {occ("F", 12.0): (0.48, 0.45), occ("F", 12.5): (0.27, 0.25), occ("F", 11.5): (0.80, 0.77), occ("F", 14.0): (0.05, 0.04)}
EXIT = (0.70, 0.66)


def fake_get(url):
    if "snapshots?symbols=" in url:
        s = url.split("symbols=")[1].split("&")[0]
        return {"snapshots": {s: {"latestQuote": {"ap": EXIT[0], "bp": EXIT[1]}}}}
    return {"snapshots": {k: {"latestQuote": {"ap": a, "bp": b}} for k, (a, b) in QUOTES.items() if k.startswith(url.split("/snapshots/")[1].split("?")[0])}}


m.dp.get = fake_get
p = m.pick("F", 12.1, today)
assert p["strike"] == 12.0 and p["ask"] == 0.48 and abs(p["otmPct"]) <= 3 and p["spreadPct"] > 0, p     # $12.50 is 3.3% away: not taken
QUOTES2 = dict(QUOTES); QUOTES.pop(occ("F", 12.0))
assert m.pick("F", 12.1, today) is None            # only the too-far and too-expensive calls are left: no trade
QUOTES.update(QUOTES2)

days = [(date(2025, 12, 1) + timedelta(days=i)).isoformat() for i in range(260)]
dip = lambda top: [top * (0.8 + 0.2 * i / 256) for i in range(257)] + [top * 1.0, top * 0.985, top * 0.972]
bars = {"F": list(zip(days, dip(12.45))), "AMD": list(zip(days, dip(160.0)))}      # both dip; AMD is far above $25
for sym in bars:
    c = [x for _, x in bars[sym]]; assert c[-1] > sum(c[-200:]) / 200 and m.dp.rsi2(c[-31:]) < 5, "test setup: Dip signal"
QUOTES[occ("AMD", 155.0)] = (0.40, 0.38)
led = m.step(m.new_ledger(), bars, today, ["F", "AMD"])
st = led["strategies"]["cheapstock"]
assert list(st["open"]) == ["F"] and led["mode"] == "paper", st["open"]            # AMD skipped: not a cheap stock
pos = st["open"]["F"]; assert pos["ask"] * 100 + m.dp.FEE <= m.CAP
nxt = (date.fromisoformat(days[-1]) + timedelta(days=1)).isoformat()
led = m.step(led, {"F": bars["F"] + [(nxt, 12.6)]}, today, ["F", "AMD"])
t = led["strategies"]["cheapstock"]["trades"][0]
assert t["why"] == "bounce" and t["pnlUsd"] == round((0.66 - pos["ask"]) * 100 - 0.10, 2)
ids = [r["id"] for r in led["leaderboard"]]
assert ids == ["cheapstock", "cheapstock_10to25", "cheapstock_under10", "cheapstock_livequote", "cheapstock_live"], ids
assert led["leaderboard"][1]["trades"] == 1 and led["leaderboard"][2]["trades"] == 0
assert led["leaderboard"][3]["trades"] == 1                       # F's quote was 6.5% wide: the live filters take it too

# ---- Live-rule mirror: the live desk's quote filters and exits -------------------------------------------------
import json
cfg = json.load(open(os.path.join(HERE, "optbuy_config.json")))
so = importlib.util.spec_from_file_location("optbuy_bot", os.path.join(HERE, "optbuy_bot.py"))
ob = importlib.util.module_from_spec(so); so.loader.exec_module(ob)
rc = cfg["rules"]["cheapStock"]
for b, a in ((0.45, 0.48), (0.20, 0.40), (0.05, 0.09), (1.00, 1.30), (0.30, 0.31)):
    assert m._forecast(rc, b, a) == ob.forecast(rc, b, a), (b, a)       # same formula as the live desk
ok = m.live_quote_ok(cfg)
assert ok(0.45, 0.48) and not ok(0.20, 0.40) and not ok(0.28, 0.47)     # DOC's real paper quote (51% wide) is refused
tight = {**cfg, "contract": {**cfg["contract"], "maxSpreadPctOfMid": 5}}
assert not m.live_quote_ok(tight)(0.45, 0.48)                           # the cap is read from the live config

mt = led["strategies"]["cheapstock_live"]["trades"][0]                  # the mirror bought F too, then:
assert mt["why"] == "take-profit" and mt["exitBid"] == 0.53 and mt["pnlUsd"] == round((0.53 - 0.48) * 100 - 0.10, 2), mt
assert led["mode"] == "paper" and led["strategies"]["cheapstock"]["trades"][0]["why"] == "bounce"

# a wide quote: the original desk buys it, the mirror does not
QUOTES.clear(); QUOTES[occ("F", 12.0)] = (0.40, 0.20)
led2 = m.step(m.new_ledger(), {"F": bars["F"]}, today, ["F"], cfg=cfg, quoter=lambda s: (0, 0))
assert list(led2["strategies"]["cheapstock"]["open"]) == ["F"] and not led2["strategies"]["cheapstock_live"]["open"]
assert "no quote the live desk would buy" in led2["runs"][-1]["detail"]

# exits, one evening each, from a fresh mirror position bought at 0.48 on a tight quote
QUOTES.clear(); QUOTES[occ("F", 12.0)] = (0.48, 0.45)
def mirror_after(close, bid, extra_days=1):
    l0 = m.step_live({"strategies": {}, "runs": [{"detail": "x"}]}, {"F": bars["F"]}, today, ["F"], cfg)
    assert list(l0["strategies"]["cheapstock_live"]["open"]) == ["F"]
    more = [((date.fromisoformat(days[-1]) + timedelta(days=i + 1)).isoformat(), close) for i in range(extra_days)]
    pos = dict(l0["strategies"]["cheapstock_live"]["open"]["F"])
    l1 = m.step_live(l0, {"F": bars["F"] + more}, today, ["F"], cfg, quoter=lambda s: (bid, bid + 0.02))
    return l1["strategies"]["cheapstock_live"], pos
st, pos = mirror_after(bars["F"][-1][1] * 0.999, 0.30)                  # no bounce, premium -37.5%: premium stop at the bid
assert st["trades"][0]["why"] == "premium stop (-30%)" and st["trades"][0]["exitBid"] == 0.30, st["trades"]
st, pos = mirror_after(pos["etfPx"] * 0.94, 0.40)                       # stock 6% lower: stock stop
assert st["trades"][0]["why"] == "stock stop"
st, pos = mirror_after(bars["F"][-1][1] * 0.999, 0.40)                  # nothing fires: still held
assert not st["trades"] and list(st["open"]) == ["F"]
st, pos = mirror_after(pos["etfPx"] * 0.94, 0.0)                        # stock stop fires but the bid is 0: keeps it, retries
assert not st["trades"] and list(st["open"]) == ["F"]
# no exit on the day it was bought, and one option at a time
l0 = m.step_live({"strategies": {}, "runs": [{"detail": "x"}]}, {"F": bars["F"], "G": bars["F"]}, today, ["F", "G"], cfg)
assert len(l0["strategies"]["cheapstock_live"]["open"]) == 1 and "one option at a time" in l0["runs"][-1]["detail"]
l0["strategies"]["cheapstock_live"]["lastDay"] = None
l1 = m.step_live(l0, {"F": bars["F"]}, today, ["F"], cfg, quoter=lambda s: (9.9, 10.0))
assert not l1["strategies"]["cheapstock_live"]["trades"]               # same day as entry: no sale, even at a big gain
print("ok")
