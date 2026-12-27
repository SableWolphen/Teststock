"""Full-speed paper trader (board 2026-12-19). Run: python claudebot/test_fast_paper.py
Signals fire exactly when the backtest would enter, orders are paper-only brackets, fills reconcile honestly."""
import importlib.util
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("fp", os.path.join(HERE, "fast_paper.py"))
fp = importlib.util.module_from_spec(spec); spec.loader.exec_module(fp)
dtb = fp.dtb

T0 = datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc)      # 9:30 ET (January: UTC-5)


def bars(path):
    return [{"t": T0 + timedelta(minutes=5 * i), "o": o, "h": h, "l": l, "c": c, "v": 1000.0} for i, (o, h, l, c) in enumerate(path)]


def full_day_entry(st, p, path, pc):
    """What the backtest itself says on the whole day."""
    t = dtb.simulate(st, p, bars(path) + bars([(path[-1][3],) * 4] * (78 - len(path)))[len(path):], pc)
    return t and t["entryT"]


# --- ORB (15-minute range, no target): fires on the bar right after the first close above the range, never before/after
orb = {"mins": 15, "r": None}
path = [(10.0, 10.1, 9.9, 10.0)] * 3 + [(10.0, 10.08, 9.95, 10.05), (10.05, 10.2, 10.0, 10.15)] + [(10.15, 10.2, 10.1, 10.18)] * 5
assert fp.fires_now("orb", orb, bars(path[:4]), 10.0) is None                     # still inside the range
t = fp.fires_now("orb", orb, bars(path[:5]), 10.0)                                 # 9:50 bar closes above 10.10
assert t and t["entryT"] == "2026-01-15T14:55:00Z", t                             # enter at the 9:55 bar
assert fp.fires_now("orb", orb, bars(path[:6]), 10.0) is None                     # missed it: don't chase later
assert full_day_entry("orb", orb, path, 10.0) == t["entryT"]                      # same as the backtest on the full day
assert fp.fires_now("orb", orb, bars(path[:3]), 10.0) is None                     # placeholder bars never trigger

# --- gap-down: only at 9:35; gaplive only at 9:45; not when the gap is too small or already filled
gp = {"gap": 1.0, "stop": 1.0}
g = [(9.70, 9.75, 9.65, 9.72)] * 4
assert fp.fires_now("gap", gp, bars(g[:1]), 10.0)["entryT"] == "2026-01-15T14:35:00Z"
assert fp.fires_now("gap", gp, bars(g[:2]), 10.0) is None
assert fp.fires_now("gaplive", gp, bars(g[:3]), 10.0)["entryT"] == "2026-01-15T14:45:00Z"
assert fp.fires_now("gaplive", gp, bars(g[:2]), 10.0) is None
assert fp.fires_now("gap", gp, bars([(9.95, 9.96, 9.94, 9.95)]), 10.0) is None    # only 0.5% down
assert fp.fires_now("gap", gp, bars(g[:1]), None) is None and fp.fires_now("gap", gp, [], 10.0) is None

# --- VWAP dip: earliest at 10:35 (needs the 10:30 bar), never on a placeholder
vw = {"k": 0.3}
v = [(10.0, 10.02, 9.98, 10.0)] * 12 + [(9.99, 9.99, 9.90, 9.95)]
assert fp.fires_now("vwap", vw, bars(v[:12]), 10.0) is None
assert fp.fires_now("vwap", vw, bars(v[:13]), 10.0)["entryT"] == "2026-01-15T15:35:00Z"

# --- midday momentum: decided on the bar closing at 12:30
mom = {"m": 0.6}
mm = [(10.0, 10.01, 9.99, 10.0)] * 30 + [(10.05, 10.12, 10.05, 10.1)] * 30
assert fp.fires_now("mom", mom, bars(mm[:35]), 10.0) is None
assert fp.fires_now("mom", mom, bars(mm[:36]), 10.0)["entryT"] == "2026-01-15T17:30:00Z"

# --- stop/target levels follow the backtest rules
b = bars(path[:5])
assert fp.levels("orb", orb, b, 10.0, 10.15) == (9.9, None)
st, tg = fp.levels("gap", gp, bars(g[:1]), 10.0, 9.72)
assert abs(st - 9.72 * 0.99) < 1e-9 and tg == 10.0
assert fp.levels("gap", gp, bars(g[:1]), 9.725, 9.72) is None                    # target within 0.1%: nothing to gain
assert fp.levels("orb", orb, b, 10.0, 9.85) is None                              # already below the range low
st, tg = fp.levels("vwap", vw, bars(v[:13]), 10.0, 9.95)
assert tg > 9.95 and abs(st - 9.95 * 0.997) < 1e-9
assert fp.levels("mom", mom, bars(mm[:36]), 10.0, 10.1)[1] is None
assert fp.levels("nope", {}, b, 10.0, 10.0) is None

# --- prices and orders: paper brackets, whole shares, stops round down and targets up
assert fp.rp(9.6237) == 9.62 and fp.rp(9.6211, up=True) == 9.63 and fp.rp(0.53219) == 0.5321
o = fp.order_body("2026-01-15", "gap", "CIFR", 9.72, 9.6228, 10.0)
assert o["order_class"] == "bracket" and o["qty"] == "102" and o["stop_loss"]["stop_price"] == "9.62" and o["take_profit"]["limit_price"] == "10"
assert o["client_order_id"] == "cbfast-2026-01-15-gap-CIFR" and o["type"] == "market" and o["time_in_force"] == "day"
o2 = fp.order_body("2026-01-15", "orb", "NVDA", 1450.0, 1440.0, None)
assert o2["order_class"] == "oto" and "take_profit" not in o2 and o2["qty"] == "1"

# --- choosing: the best-ranked pair firing now
top = [{"pair": "orb|AAA"}, {"pair": "gap|BBB"}, {"pair": "vwap|CCC"}]
assert fp.choose(top, {"vwap|CCC": 1, "gap|BBB": 2})[:2] == (2, {"pair": "gap|BBB"})
assert fp.choose(top, {"mom|ZZZ": 1}) is None

# --- wake-up timing: 20 s after each 5-minute boundary
w = lambda m, s: fp.wake_in(datetime(2026, 1, 15, 9, m, s, tzinfo=fp.ET))
assert w(35, 0) == 20 and w(35, 25) == 295 and w(37, 0) == 200 and w(39, 59) == 21

# --- reconcile real paper fills: target leg, stop leg, our own time exit, and a position still open
E = lambda cid, sym, q, px, legs: {"client_order_id": cid, "symbol": sym, "side": "buy", "status": "filled", "filled_qty": str(q),
                                  "filled_avg_price": str(px), "filled_at": "2026-01-15T14:36:00Z", "legs": legs}
L = lambda typ, q, px, at="2026-01-15T15:10:00Z": {"side": "sell", "type": typ, "filled_qty": str(q), "filled_avg_price": str(px), "filled_at": at}
orders = [
    E("cbfast-2026-01-15-gap-CIFR", "CIFR", 100, 9.70, [L("limit", 100, 10.00), L("stop", 0, 0)]),
    E("cbfast-2026-01-16-orb-NVDA", "NVDA", 1, 150.0, [L("stop", 1, 148.5)]),
    E("cbfast-2026-01-20-mom-AMD", "AMD", 4, 200.0, [L("stop", 0, 0)]),
    {"client_order_id": "cbfast-x-2026-01-20-mom-AMD", "symbol": "AMD", "side": "sell", "type": "market", "status": "filled",
     "filled_qty": "4", "filled_avg_price": "201.0", "filled_at": "2026-01-20T20:41:00Z"},
    E("cbfast-2026-01-21-vwap-TSLA", "TSLA", 2, 400.0, [L("stop", 0, 0)]),
    {"client_order_id": "cbfast-2026-01-22-orb-XYZ", "symbol": "XYZ", "side": "buy", "status": "canceled", "filled_qty": "0"},
]
done, still = fp.reconcile(orders)
assert set(done) == {"cbfast-2026-01-15-gap-CIFR", "cbfast-2026-01-16-orb-NVDA", "cbfast-2026-01-20-mom-AMD"}, done
c = done["cbfast-2026-01-15-gap-CIFR"]
assert c["reason"] == "target" and c["day"] == "2026-01-15" and c["strategy"] == "gap" and abs(c["retPct"] - 100 * (10 / 9.7 - 1)) < 1e-3
assert done["cbfast-2026-01-16-orb-NVDA"]["reason"] == "stop" and done["cbfast-2026-01-16-orb-NVDA"]["retPct"] == -1.0
assert done["cbfast-2026-01-20-mom-AMD"]["reason"] == "time" and done["cbfast-2026-01-20-mom-AMD"]["retPct"] == 0.5
assert still == ["cbfast-2026-01-21-vwap-TSLA"]
assert fp.exit_client_id("cbfast-2026-01-20-mom-AMD") == "cbfast-x-2026-01-20-mom-AMD"

# --- paper only: http() refuses anything but Alpaca's paper trading API and market data
for bad in ("https://api.alpaca.markets/v2/orders", "https://example.com/x", "https://paper-api.alpaca.markets.evil.com/v2/orders"):
    try:
        fp.http("POST", bad, {})
        raise SystemExit(f"http() let {bad} through")
    except AssertionError:
        pass
src = open(os.path.join(HERE, "fast_paper.py")).read()
for bad in ("mcp__", "robinhood_", "place_equity", "\"https://api.alpaca.markets"):
    assert bad not in src, bad
assert fp.PAPER == "https://paper-api.alpaca.markets"
# --- wait chain (CEO 2026-12-27): sleeps to 9:20 ET on the next trading day, hands off before GitHub's 6-hour limit
ET = fp.ET
at = lambda *a: datetime(*a, tzinfo=ET)
assert fp.wait_plan(at(2026, 12, 28, 9, 0)) == ("trade", 1200.0)                 # Monday morning: 20 min to go
assert fp.wait_plan(at(2026, 12, 28, 9, 50)) == ("trade", 0.0)                   # already open: trade at once
assert fp.wait_plan(at(2026, 12, 28, 6, 0)) == ("trade", 200 * 60.0)             # 3h20 to go: one sleep
assert fp.wait_plan(at(2026, 12, 28, 16, 0)) == ("wait", fp.RELAY_MIN * 60.0)    # after the close: relay overnight
assert fp.wait_plan(at(2026, 12, 29, 4, 0)) == ("trade", 320 * 60.0)
assert fp.wait_plan(at(2026, 12, 26, 12, 0))[0] == "wait"                       # Saturday: relay through the weekend
assert fp.wait_plan(at(2026, 12, 31, 15, 30)) == ("wait", fp.RELAY_MIN * 60.0)   # too late to enter today
assert fp.wait_plan(at(2027, 1, 1, 6, 0))[0] == "wait"                          # New Year's Day holiday: wait for Jan 4
assert fp.wait_plan(at(2027, 1, 4, 5, 0)) == ("trade", 260 * 60.0)
assert fp.wait_plan(at(2026, 12, 24, 12, 15)) == ("wait", fp.RELAY_MIN * 60.0)    # early close: last entry 12:10 ET
assert fp.wait_plan(at(2026, 12, 24, 12, 5)) == ("trade", 0.0)
wf = open(os.path.join(os.path.dirname(HERE), ".github", "workflows", "claudebot-fast-paper.yml")).read()
assert "fast_paper.py wait" in wf and "claudebot-fast-paper.yml/dispatches" in wf and "mode" in wf
print("fast-paper ok")
