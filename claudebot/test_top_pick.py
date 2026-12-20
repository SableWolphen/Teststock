"""Top-pick desk and research (board 2026-12-19). Run: python claudebot/test_top_pick.py
Ranks use earlier sessions only, only the top list is ever traded, and nothing here can reach a live desk."""
import importlib.util
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import top_pick as tp  # noqa: E402

# --- scoring: too few trades, weak profit factor or a negative average never make the list
S = {}
for r in (1.0, 1.0, -0.2, 0.8, 0.5):
    tp.add(S, "vwap|AAA", r)
for r in (1.0, -1.0, 1.0, -1.0, 0.1):
    tp.add(S, "orb|BBB", r)            # PF ~1.05: below 1.3
for r in (3.0, 3.0, 3.0):
    tp.add(S, "gap|CCC", r)            # only 3 trades: not rankable yet
for r in (0.4,) * 30 + (-0.1,) * 5:
    tp.add(S, "mom|DDD", r)            # many modest wins: shrinkage favours it over AAA's 5 trades
R = tp.rank(S)
assert [p for p, _ in R] == ["mom|DDD", "vwap|AAA"], R
assert tp.pair_score(4, 10, 0, 4) is None and tp.pair_score(5, 1, 2, 1) is None and tp.pair_score(5, 2, 1, -1) is None

# add/remove is symmetric (the research's rolling window relies on it)
S2 = {}
tp.add(S2, "x|Y", 1.5); tp.add(S2, "x|Y", -0.5); tp.add(S2, "x|Y", 1.5, sign=-1); tp.add(S2, "x|Y", -0.5, sign=-1)
assert S2 == {}, S2

# --- picking: only top-list pairs, earliest entry first, same time -> better rank, one per stock
ranked = [("vwap|AAA", 0.5), ("mom|DDD", 0.4), ("orb|EEE", 0.3)]
sig = [
    {"strategy": "orb", "symbol": "ZZZ", "entryT": "2026-12-18T14:35:00Z"},   # earliest but not on the list
    {"strategy": "mom", "symbol": "DDD", "entryT": "2026-12-18T17:35:00Z"},
    {"strategy": "orb", "symbol": "EEE", "entryT": "2026-12-18T15:00:00Z"},
    {"strategy": "vwap", "symbol": "AAA", "entryT": "2026-12-18T15:00:00Z"},
    {"strategy": "gap", "symbol": "AAA", "entryT": "2026-12-18T14:40:00Z"},   # AAA, but gap|AAA isn't ranked
]
p1 = tp.pick(sig, ranked, n=1)
assert [(x["strategy"], x["symbol"], x["rank"]) for x in p1] == [("vwap", "AAA", 1)], p1
p3 = tp.pick(sig, ranked, n=3)
assert [x["symbol"] for x in p3] == ["AAA", "EEE", "DDD"], p3
assert tp.pick(sig, [], n=1) == [] and tp.pick([], ranked) == []
assert tp.pick(sig, ranked, k=1, n=3) == [dict(sig[3], rank=1, rankScore=0.5)]

# --- summary and gates
s = tp.summarize([0.01] * 20 + [-0.005] * 15, sessions=35)
assert s["trades"] == 35 and s["profitFactor"] == round(0.2 / 0.075, 2) and s["pnlUsd"] == round(25 * (0.2 - 0.075), 2)
g = tp.gates(s)
assert g["passed"], g
assert not tp.gates(tp.summarize([0.01] * 20 + [-0.005] * 15, sessions=12))["passed"]          # too few sessions
assert not tp.gates(tp.summarize([0.001] * 20 + [-0.001] * 15, sessions=35))["checks"]["profitAtDoubleCost"]
assert tp.summarize([])["trades"] == 0 and not tp.gates(tp.summarize([]))["passed"]
big = tp.summarize([0.002, -0.001] * 2500)                                                        # normal approximation path
assert big["trades"] == 5000 and big["bootstrapLowPct"] is not None

# universe: ~400 names, the Dip desk funds first, no duplicates
U = tp.universe()
assert len(U) == len(set(U)), "duplicates"
assert len(U) >= 350, len(U)
assert "SPY" in U[:10] and "IBIT" in U

# --- research replay: walk-forward, a pair that only works on the day being traded is never picked that day
spec = importlib.util.spec_from_file_location("tpr", os.path.join(HERE, "top_pick_research.py"))
tpr = importlib.util.module_from_spec(spec); spec.loader.exec_module(tpr)
days = [(datetime(2025, 1, 2) + timedelta(days=i)).date().isoformat() for i in range(tpr.WARMUP + 30)]
sigs = {}
for i, d in enumerate(days):
    sigs[d] = [{"day": d, "strategy": "vwap", "symbol": "GOOD", "entryT": d + "T16:00:00Z", "ret": 0.006 if i % 4 else -0.002, "reason": "t"},
               {"day": d, "strategy": "orb", "symbol": "BAD", "entryT": d + "T14:40:00Z", "ret": -0.004, "reason": "s"}]
    sigs[d].append({"day": d, "strategy": "gaplive", "symbol": "HOURLY", "entryT": d + "T14:45:00Z", "ret": 0.004 if i % 3 else -0.003, "reason": "t"})
LATE = days[-5]
sigs[LATE].append({"day": LATE, "strategy": "mom", "symbol": "LUCKY", "entryT": LATE + "T14:35:00Z", "ret": 0.5, "reason": "t"})
pol, picks, _ = tpr.replay(days, sigs)
assert len(pol["top1"]) == 30 and all(len(rs) == 1 for _, rs in pol["top1"]), pol["top1"][:3]
assert "BAD" not in {p["symbol"] for p in picks} and "LUCKY" not in {p["symbol"] for p in picks}   # BAD fires first but never ranks; LUCKY had no history
assert sum(len(rs) for _, rs in pol["every"]) == 91                                          # every: all 3 a day + LUCKY
# the hourly-tradable variant only ever takes the gaplive pair, even though GOOD ranks higher and HOURLY fires earlier
assert len(pol["top1live"]) == 30 and all(len(rs) == 1 for _, rs in pol["top1live"])
assert {p["symbol"] for p in picks} <= {"GOOD", "HOURLY"} and "gaplive" in tp.LIVE_STRATEGIES
d = tpr.describe(pol["top1"])
assert d["trades"] == 30 and d["hundredDollarEnd"] > 100 and d["months"] >= 1
e = tpr.describe(pol["every"])
assert e["tradesPerSession"] == 3.0 and e["trades"] == 91

# rolling window: after LOOKBACK sessions an old pair's record is forgotten
days2 = [(datetime(2025, 1, 2) + timedelta(days=i)).date().isoformat() for i in range(tp.LOOKBACK + tpr.WARMUP + 5)]
sigs2 = {d: ([{"day": d, "strategy": "vwap", "symbol": "OLD", "entryT": d + "T16:00:00Z", "ret": 0.01, "reason": "t"}] if i < 10 else
             [{"day": d, "strategy": "vwap", "symbol": "OLD", "entryT": d + "T16:00:00Z", "ret": -0.01, "reason": "t"}] if i == len(days2) - 1 else [])
         for i, d in enumerate(days2)}
pol2, picks2, stats2 = tpr.replay(days2, sigs2)
assert picks2 == [], picks2                                  # its ten wins fell out of the 60-session window

# --- the lab's forward desk: one pick a session from the list ranked BEFORE the session, recorded once
spec = importlib.util.spec_from_file_location("dw", os.path.join(HERE, "daytrade_wide.py"))
dw = importlib.util.module_from_spec(spec); spec.loader.exec_module(dw)
led = {"pairs": {"vwap|AAA": {"name": "VWAP dip on AAA", "trades": 8, "wins": 6, "gain": 2.0, "loss": 0.4, "retSum": 6.4}}}
made = [{"day": "2026-12-18", "strategy": "orb", "symbol": "ZZZ", "entryT": "2026-12-18T14:35:00Z", "retPct": 2.0, "pnlUsd": 0.5, "reason": "target"},
        {"day": "2026-12-18", "strategy": "vwap", "symbol": "AAA", "entryT": "2026-12-18T16:00:00Z", "retPct": -0.4, "pnlUsd": -0.1, "reason": "stop"}]
out = dw.top_pick_day(led, made, "2026-12-18", tp.rank(led["pairs"]))
T = led["topPick"]
assert out["pick"]["symbol"] == "AAA" and T["stats"]["trades"] == 1 and T["stats"]["pnlUsd"] == -0.1 and not T["gates"]["passed"]
assert T["topListUsed"][0]["name"] == "VWAP dip on AAA"
assert dw.top_pick_day(led, made, "2026-12-18", tp.rank(led["pairs"])) is None and T["stats"]["trades"] == 1   # same day twice: once
out2 = dw.top_pick_day(led, made, "2026-12-19", [])
assert out2["pick"] is None and "no pair" in out2["detail"] and T["stats"]["sessionsWatched"] == 2
assert dw.next_top_list(led)[0]["pair"] == "vwap|AAA"
assert "PAPER ONLY" in T["note"]
# hourly variant: only gaplive signals, from gaplive pairs ranked before the session
led2 = {"pairs": {"vwap|AAA": {"name": "VWAP dip on AAA", "trades": 8, "wins": 6, "gain": 2.0, "loss": 0.4, "retSum": 6.4},
                  "gaplive|BBB": {"name": "Gap-down buy (live timing) on BBB", "trades": 6, "wins": 4, "gain": 1.0, "loss": 0.3, "retSum": 3.0}}}
made2 = made + [{"day": "2026-12-18", "strategy": "gaplive", "symbol": "BBB", "entryT": "2026-12-18T14:45:00Z", "retPct": 0.8, "pnlUsd": 0.2, "reason": "target"}]
dw.top_pick_day(led2, made2, "2026-12-18", tp.rank(led2["pairs"]))
H = led2["topPick"]["hourly"]
assert [t["symbol"] for t in H["trades"]] == ["BBB"] and led2["topPick"]["today"]["pick"]["symbol"] == "BBB"   # BBB also fires first overall
assert H["stats"]["trades"] == 1 and not H["gates"]["passed"]

# nothing in the Top-pick code can place an order or touch a live config
for f in ("top_pick.py", "top_pick_research.py"):
    src = open(os.path.join(HERE, f)).read()
    for bad in ("place_", "review_equity", "review_option", "governor.py check", "mcp__"):
        assert bad not in src, (f, bad)
print("top-pick ok")

# --- hourly run + Robinhood OCO exits (board 2026-12-19 follow-up) and the penny-spread cost
assert abs(tpr.tick_cost(5.0) - 0.002) < 1e-12 and tpr.tick_cost(None) == 0 and tpr.tick_cost(50) < tpr.tick_cost(5)


def day_bars(path, start=datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc)):
    """path: list of (o, h, l, c), one per 5-minute bar from 9:30 ET (Jan: ET = UTC-5)."""
    return [{"t": start + timedelta(minutes=5 * i), "o": o, "h": h, "l": l, "c": c, "v": 1000.0} for i, (o, h, l, c) in enumerate(path)]


flat = [(10.0, 10.02, 9.98, 10.0)] * 78
gp = {"gap": 1.0, "stop": 1.0}
# gap-down: opens 9.70 vs 10.00 close; bought at the 9:45 bar (the 8:44 CT run), fills back to 10.00 by 11:00
g = [(9.70, 9.72, 9.68, 9.70)] * 15 + [(9.90, 10.05, 9.89, 10.0)] + [(10.0, 10.02, 9.98, 10.0)] * 62
h = tpr.bracket("gaplive", gp, day_bars(g), 10.0, {"entryT": "2026-01-15T14:45:00Z"})
assert h["entryT"] == "2026-01-15T14:45:00Z" and h["entry"] == 9.70 and h["reason"] == "target", h
assert abs(h["ret"] - (10.0 / 9.70 * (1 - tpr.dtb.COST) / (1 + tpr.dtb.COST) - 1)) < 1e-12
# nothing left to gain (already within 0.25% of yesterday's close at the run): no trade
g2 = [(9.70, 9.72, 9.68, 9.70)] * 3 + [(9.99, 9.99, 9.99, 9.99)] * 75
assert tpr.bracket("gap", gp, day_bars(g2), 10.0, {"entryT": "2026-01-15T14:35:00Z"}) is None
# stop: broker stop-market fills at the stop, or at the open if it gaps through
g3 = [(9.70, 9.72, 9.68, 9.70)] * 3 + [(9.70, 9.70, 9.70, 9.70)] * 12 + [(9.70, 9.71, 9.40, 9.45)] + [(9.45, 9.46, 9.44, 9.45)] * 62
h3 = tpr.bracket("gap", gp, day_bars(g3), 10.0, {"entryT": "2026-01-15T14:35:00Z"})
assert h3["reason"] == "stop" and h3["entry"] == 9.70 and abs(h3["ret"] - (9.70 * 0.99 / 9.70 * (1 - tpr.dtb.COST) / (1 + tpr.dtb.COST) - 1)) < 1e-12, h3
# ORB that breaks out at 10:00 ET: first run that can see it is the 10:45 bar (9:44 CT run); no target -> sold at the 2:44 CT run
o = [(10.0, 10.1, 9.9, 10.0)] * 6 + [(10.0, 10.2, 10.0, 10.15)] + [(10.15 + 0.01 * i, 10.2 + 0.01 * i, 10.1 + 0.01 * i, 10.16 + 0.01 * i) for i in range(71)]
ho = tpr.bracket("orb", {"mins": 15, "r": None}, day_bars(o), 10.0, {"entryT": "2026-01-15T15:05:00Z"})
assert ho["entryT"] == "2026-01-15T15:45:00Z" and ho["reason"] == "time", ho
assert ho["entry"] == o[15][0]                       # the 10:45 ET bar's open
# a signal after the last daytime run is never traded
assert tpr.bracket("orb", {"mins": 15, "r": None}, day_bars(o), 10.0, {"entryT": "2026-01-15T20:15:00Z"}) is None
print("bracket ok")

# --- CEO 2026-12-20: backup schedule slots skip the replay only when the list already covers the last session
import json as _json, tempfile as _tf  # noqa: E402
_r = importlib.util.spec_from_file_location("tpr_stale", os.path.join(HERE, "top_pick_research.py"))
tpr = importlib.util.module_from_spec(_r); _r.loader.exec_module(tpr)
with _tf.TemporaryDirectory() as _d:
    _p = os.path.join(_d, "r.json")
    _sat = datetime(2026, 12, 19, 10, 47, tzinfo=timezone.utc)          # Saturday morning after Fri 12-18
    assert tpr.list_is_current(_sat, _p) == (False, None, "2026-12-18")   # no file: run
    with open(_p, "w") as _f:
        _json.dump({"liveTopList": {"asOf": "2026-12-17", "pairs": []}}, _f)
    assert tpr.list_is_current(_sat, _p)[0] is False                      # Friday's slot never ran: run
    with open(_p, "w") as _f:
        _json.dump({"liveTopList": {"asOf": "2026-12-18", "pairs": []}}, _f)
    assert tpr.list_is_current(_sat, _p)[0] is True                       # already done: skip
    assert tpr.list_is_current(datetime(2026, 12, 22, 1, 47, tzinfo=timezone.utc), _p)[0] is False   # Monday not in yet
print("top-pick stale check ok")
