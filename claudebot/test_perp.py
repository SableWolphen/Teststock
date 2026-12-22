#!/usr/bin/env python3
"""Tests for the Bitcoin perpetual paper engine (claudebot/perp_lib.py, perp_paper.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import perp_lib as P  # noqa: E402
import perp_paper as PP  # noqa: E402


def bar(t, o, h, l, c):
    return {"t": t, "o": o, "h": h, "l": l, "c": c}


def test_liquidation_10x():
    st = P.new_state()
    P.step("hold", 10, st, bar(0, 100, 100, 100, 100), [100], [], False)
    assert st["pos"]["dir"] == 1
    ev = P.step("hold", 10, st, bar(3600, 100, 100, 90, 95), [100, 95], [], False)
    assert ev == ["liquidated"] and st["trades"][-1]["pnlUsd"] == -P.MARGIN_USD and st["pos"] is None
    # 1x survives the same drop
    st = P.new_state()
    P.step("hold", 1, st, bar(0, 100, 100, 100, 100), [100], [], False)
    assert P.step("hold", 1, st, bar(3600, 100, 100, 90, 95), [100, 95], [], False) == []


def test_funding_sign_and_costs():
    for d, strat in ((1, "sma50long"), (-1, "sma50")):
        st = P.new_state()
        st["pos"] = {"dir": d, "entry": 100, "t": 0, "lev": 1, "margin": 17, "notional": 17, "funding": 0.0, "age": 0}
        for i in range(8):
            P.step(strat, 1, st, bar(3600 * (i + 1), 100, 100, 100, 100), [100] * 5, [], False, funding_8h=0.001)
        f = st["pos"]["funding"]
        assert abs(f - d * 17 * 0.001) < 1e-9, f  # longs pay, shorts receive
    st = P.new_state()
    P.step("trend3h", 1, st, bar(0, 100, 100, 100, 104), [100, 100, 100, 104], [], False)
    P.step("trend3h", 1, st, bar(3600, 104, 104, 90, 90), [100, 100, 104, 90], [], False)
    t = st["trades"][-1]
    assert abs(t["pnlUsd"] - (17 * (90 / 104 - 1) - 2 * P.COST_SIDE * 17 - t["funding"])) < 1e-3


def test_dip_stop_and_target():
    st = P.new_state()
    P.step("dip1h", 3, st, bar(0, 100, 100, 98, 98), [100, 98], [], False)
    assert st["pos"]["dir"] == 1
    assert P.step("dip1h", 3, st, bar(3600, 98, 98, 95, 96), [100, 98, 96], [], False) == ["stop"]
    assert abs(st["trades"][-1]["exit"] - 96.04) < 0.01
    st = P.new_state()
    P.step("dip1h", 1, st, bar(0, 100, 100, 98, 98), [100, 98], [], False)
    assert P.step("dip1h", 1, st, bar(3600, 98, 101, 98, 100), [100, 98, 100], [], False) == ["target"]


def test_daily_rules_need_history_and_day_close():
    assert P.decide("sma50", 0, [1], [1] * 49, True, 0) is None
    assert P.decide("sma50", 0, [1], [1] * 49 + [2], False, 0) is None
    assert P.decide("sma50", 0, [1], [1] * 49 + [2], True, 0) == 1
    assert P.decide("sma50long", 1, [1], [2] * 49 + [1], True, 0) == 0
    assert P.decide("donchian20", 0, [1], [5] * 20 + [6], True, 0) == 1
    assert P.decide("donchian20", 1, [1], [5] * 10 + [6] * 10 + [5.5], True, 0) == 0


def test_paper_idempotent_and_starts_now():
    led = PP.empty_ledger()
    hourly = [bar(3600 * i, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(10)]
    PP.process(led, hourly, [], P.DEFAULT_FUNDING_8H)
    assert led["lastBar"] == hourly[-1]["t"]
    n = sum(len(v["trades"]) for v in led["variants"].values())
    assert PP.process(led, hourly, [], P.DEFAULT_FUNDING_8H) == []  # same bars: nothing happens
    assert sum(len(v["trades"]) for v in led["variants"].values()) == n
    assert led["liveEligible"] is False and all(v["lev"] <= 3 for v in led["variants"].values())
    lb = PP.leaderboard(led, 110)
    assert lb and any(r["id"] == "notrade" for r in lb)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("perp tests ok")
