"""Day-trade paper desk scenarios. Run: python claudebot/test_daytrade_paper.py"""
import copy, importlib.util, os
from datetime import datetime, timedelta, timezone
sp = importlib.util.spec_from_file_location("dp", os.path.join(os.path.dirname(os.path.abspath(__file__)), "daytrade_paper.py"))
dp = importlib.util.module_from_spec(sp); sp.loader.exec_module(dp)

t0 = datetime(2026, 11, 4, 14, 30, tzinfo=timezone.utc)          # 9:30 ET
def rh(n, drift=0.02, start=100.0):
    out = []
    for i in range(n):
        p = start + (drift * i if i > 6 else 0) + (0.1 if i % 2 else 0)
        out.append({"begins_at": (t0 + timedelta(minutes=5 * i)).isoformat().replace("+00:00", "Z"), "open_price": str(p), "high_price": str(p + 0.15),
                    "low_price": str(p - 0.15), "close_price": str(p + 0.05), "volume": 1000})
    return out
full = {"date": "2026-11-04", "prevClose": {"SPY": 100.0, "QQQ": 103.0},
        "data": {"results": [{"symbol": "SPY", "bars": rh(75)}, {"symbol": "QQQ", "bars": rh(75, 0.01, 101.0)}]}}
led = {"mode": "paper", "days": [], "strategies": {}, "runs": []}
out = dp.run(copy.deepcopy(full), led)
assert out["status"] == "ok", out
assert led["mode"] == "paper" and "2026-11-04" in led["days"]
orb = led["strategies"]["orb"]["trades"]; assert orb and all(t["day"] == "2026-11-04" for t in orb)
gap = led["strategies"]["gap"]["trades"]; assert any(t["symbol"] == "QQQ" for t in gap), gap   # QQQ opened ~1.9% below 103
assert all(abs(t["pnlUsd"] - 25 * t["retPct"] / 100) < 0.01 for s in led["strategies"].values() for t in s["trades"])
assert dp.run(copy.deepcopy(full), led)["status"] == "skip"                                       # once per day
early = {**full, "date": "2026-11-05", "data": {"results": [{"symbol": "SPY", "bars": [{**b, "begins_at": b["begins_at"].replace("11-04", "11-05")} for b in rh(40)]}]}}
assert dp.run(early, led)["status"] == "wait"                                                      # day not finished yet
assert led["leaderboard"] and {r["id"] for r in led["leaderboard"]} == {"orb", "gap", "vwap", "mom", "gaplive"}
print("all day-trade paper scenarios pass")

# GitHub edition: a run that starts after midnight New York time still replays the missed sessions.
os.environ.setdefault("ALPACA_API_KEY", "x"); os.environ.setdefault("ALPACA_API_SECRET", "x")
sp2 = importlib.util.spec_from_file_location("dpg", os.path.join(os.path.dirname(os.path.abspath(__file__)), "daytrade_paper_gh.py"))
dpg = importlib.util.module_from_spec(sp2); sp2.loader.exec_module(dpg)
assert dpg.missing_sessions({"2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08", "2026-12-11"}, ["2026-12-03", "2026-12-04"], "2026-12-11") == ["2026-12-07", "2026-12-08", "2026-12-11"]
assert dpg.missing_sessions({"2026-12-04"}, ["2026-12-04"], "2026-12-05") == []
assert dpg.missing_sessions({"2026-12-08"}, [], "2026-12-08") == ["2026-12-08"]
assert dpg.missing_sessions({"2026-12-12"}, [], "2026-12-11") == []                                 # never a future day
daily = {"SPY": [{"t": "2026-12-07T05:00:00Z", "c": 100.0}, {"t": "2026-12-08T05:00:00Z", "c": 99.0}]}
five = [{"t": "2026-12-08T14:30:00Z", "o": 98, "h": 98.5, "l": 97.5, "c": 98.2, "v": 10}]
inp = dpg.day_input("2026-12-08", daily, lambda s, d: five)
assert inp["symbols"]["SPY"]["prevClose"] == 100.0 and len(inp["symbols"]["SPY"]["bars"]) == 1    # prior day's close, not the same day's
assert dpg.day_input("2026-12-07", daily, lambda s, d: five)["symbols"] == {}                       # no earlier close in the window
print("day-trade paper backfill scenarios pass")

# 2026-12-12 backfill: a strategy added after a day was recorded replays that day once; the others are untouched.
old = copy.deepcopy(led)
old["strategies"].pop("gaplive")
for S in old["strategies"].values():
    S.pop("days", None)                                                                            # ledgers written before per-strategy days
before = {k: len(v["trades"]) for k, v in old["strategies"].items()}
assert dp.missing_strategies(old, "2026-11-04") == ["gaplive"]
out = dp.run(copy.deepcopy(full), old)
assert out["status"] == "ok" and "backfill" in out["detail"], out
assert {k: len(v["trades"]) for k, v in old["strategies"].items() if k != "gaplive"} == before   # no double counting
assert "gaplive" in old["strategies"] and old["strategies"]["gaplive"]["days"] == ["2026-11-04"]
assert old["days"].count("2026-11-04") == 1
assert dp.run(copy.deepcopy(full), old)["status"] == "skip"                                        # once per strategy per day
assert dp.missing_strategies(old, "2026-11-04") == []
print("backfill scenarios pass")
assert dpg.holes({"2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"}, ["2026-11-02", "2026-11-03", "2026-11-05"]) == ["2026-11-04"]
assert dpg.holes({"2026-11-04"}, []) == [] and dpg.holes({"2026-12-11"}, ["2026-11-02", "2026-12-10"]) == []
print("hole-filling scenarios pass")
