import importlib.util
import os

_sp = importlib.util.spec_from_file_location("cc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "copycat_paper.py"))
cc = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(cc)


def cfg(h):
    return {"portfolios": [{"id": "a", "name": "A", "holdings": h}, {"id": "w", "name": "W", "holdings": []}]}


def test_waits_without_holdings_and_starts_with_them():
    led = cc.step({}, cfg([]), {"SPY": ("2026-12-01", 100.0)}, "t")
    assert led["portfolios"]["a"]["status"] == "waiting for holdings" and led["leaderboard"] == []
    led = cc.step(led, cfg([{"symbol": "nok", "weight": 1}]), {"SPY": ("2026-12-01", 100.0), "NOK": ("2026-12-01", 5.0)}, "t")
    b = led["portfolios"]["a"]
    assert b["status"] == "tracking" and b["startDay"] == "2026-12-01" and abs(b["history"][-1]["value"] - 25 * (1 - cc.COST)) < 1e-6
    led = cc.step(led, cfg([{"symbol": "NOK", "weight": 1}]), {"SPY": ("2026-12-02", 110.0), "NOK": ("2026-12-02", 6.0)}, "t")
    b = led["portfolios"]["a"]
    assert b["daysTracked"] == 2 and b["spyPctSinceStart"] == 10.0 and b["pctSinceStart"] > 19.9
    assert led["waiting"] == ["W"]


def test_missing_price_skips_never_guesses():
    led = cc.step({}, cfg([{"symbol": "AAA", "weight": 1}]), {"SPY": ("2026-12-01", 100.0)}, "t")
    assert "no price" in led["portfolios"]["a"]["status"] and not led["portfolios"]["a"].get("shares")


def test_holdings_change_keeps_value():
    px = {"SPY": ("d1", 100.0), "AAA": ("d1", 10.0), "BBB": ("d1", 20.0)}
    led = cc.step({}, cfg([{"symbol": "AAA", "weight": 1}]), px, "t")
    v0 = led["portfolios"]["a"]["history"][-1]["value"]
    led = cc.step(led, cfg([{"symbol": "AAA", "weight": 1}, {"symbol": "BBB", "weight": 1}]), px, "t")
    b = led["portfolios"]["a"]
    assert set(b["shares"]) == {"AAA", "BBB"} and b["changes"][-1]["movedPct"] == 50.0
    assert v0 * (1 - cc.COST) - 1e-6 < b["history"][-1]["value"] < v0 and len(b["history"]) == 1
