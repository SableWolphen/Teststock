#!/usr/bin/env python3
"""Flow paper desk: only cheap stocks, only a volume surge on an up day, at most 3 open, exits at the bid,
and only ever paper records. Made-up bars and quotes, no network."""
import importlib.util, os
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sp = importlib.util.spec_from_file_location("flow_paper", os.path.join(HERE, "flow_paper.py"))
m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
today = date(2026, 12, 10)
days = [(date(2026, 8, 1) + timedelta(days=i)).isoformat() for i in range(70)]


def series(px, surge=True, up=True, vol=2_000_000):
    c = [px * (0.9 + 0.1 * i / 68) for i in range(69)]
    c.append(c[-1] * (1.03 if up else 0.99))
    v = [vol] * 69 + [vol * (3.5 if surge else 1.1)]
    return [(d, x, y) for d, x, y in zip(days, c, v)]


g, info = m.grade(series(12.0)); assert g is not None and g >= 0.55 and info["volRatio"] >= 1.8, (g, info)
assert m.grade(series(12.0, surge=False))[0] is None             # no volume surge
assert m.grade(series(12.0, up=False))[0] is None                # surge on a down day
assert m.grade(series(60.0))[0] is None                          # not a cheap stock
assert m.grade(series(12.0, vol=100_000))[0] is None             # too thin ($1.2M a day)

picks = []
def picker(sym, px, today):
    picks.append(sym)
    return None if sym == "NOCALL" else {"symbol": f"{sym}261231C00012000", "strike": 12.0, "expiration": "2027-01-08",
                                         "ask": 0.40, "bid": 0.36, "otmPct": 0.0, "spreadPct": 10.5}
U = ["A", "B", "C", "D", "NOCALL", "BIG"]
bars = {s: series(12.0) for s in U[:5]}; bars["BIG"] = series(80.0)
led = m.step(m.new_ledger(), bars, today, U, picker=picker, quoter=lambda s: (0, 0))
st = led["strategies"]["flow_cheap"]
assert led["mode"] == "paper" and len(st["open"]) == 3 and "BIG" not in picks, (st["open"], picks)   # max 3 open, $80 stock never looked at
assert "skipped: 3 already open" in led["runs"][-1]["detail"]
assert m.step(led, bars, today, U, picker=picker)["runs"][-1]["day"] == days[-1] and len(led["runs"]) == 1   # same day twice: no-op

def evening(led, bid, n=1):
    nb = {}
    for s, b in bars.items():
        more = [((date.fromisoformat(days[-1]) + timedelta(days=i + 1)).isoformat(), b[-1][1], 2_000_000) for i in range(n)]
        nb[s] = b + more
    return m.step(led, nb, today, U, picker=lambda *a: None, quoter=lambda s: (bid, bid + 0.02))

import copy
l1 = evening(copy.deepcopy(led), 0.66)                            # +65%: take profit at the bid
t = l1["strategies"]["flow_cheap"]["trades"]
assert len(t) == 3 and all(x["why"] == "take profit" for x in t) and t[0]["pnlUsd"] == round((0.66 - 0.40) * 100 - 0.10, 2)
l2 = evening(copy.deepcopy(led), 0.22)                            # -45%: stop
assert all(x["why"] == "stop" for x in l2["strategies"]["flow_cheap"]["trades"])
l3 = evening(copy.deepcopy(led), 0.42)                            # small gain, day 1: still held
assert not l3["strategies"]["flow_cheap"]["trades"] and len(l3["strategies"]["flow_cheap"]["open"]) == 3
l4 = evening(copy.deepcopy(led), 0.42, n=10)                      # 10 trading days later: time exit
assert all(x["why"] == "time" for x in l4["strategies"]["flow_cheap"]["trades"])
r = l1["readiness"]; assert r["meetsBar"] is False and r["checks"]["trades"] is False
assert l1["leaderboard"][0]["profitFactor"] is None and l1["leaderboard"][0]["wins"] == 3
print("ok")
