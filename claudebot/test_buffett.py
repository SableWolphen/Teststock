#!/usr/bin/env python3
"""Tests for the Buffett-style screen (buffett_research.py) and paper desk (buffett_paper.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buffett_paper as BP  # noqa: E402
import buffett_research as BR  # noqa: E402


def fund(ni, eq, ltd=None, liab=None, eps=None, sh=1e9, end="2023-12-31", cik=1):
    """Fundamentals for years 2019..2023 (ni/eq oldest first)."""
    f = {}
    for i, y in enumerate(range(2019, 2024)):
        f[y] = {"ni": {cik: (ni[i], end.replace("2023", str(y)))}, "eq": {cik: (eq[i], end.replace("2023", str(y)))},
                "sh": {cik: (sh, end.replace("2023", str(y)))}, "eps": {cik: (eps, end.replace("2023", str(y)))} if eps else {},
                "ltd": {cik: (ltd, end.replace("2023", str(y)))} if ltd is not None else {}, "ltd2": {},
                "liab": {cik: (liab, end.replace("2023", str(y)))} if liab is not None else {}}
    return f


def run(f, price=50.0, cik=1):
    tick = {cik: "ABC"}
    raw = {"ABC": {"2024-06": price}}
    adj = {"ABC": {"2024-06": price}}
    return BR.screen(f, tick, raw, adj, {}, 2024)


def test_quality_passer():
    f = fund([1e9, 1.1e9, 1.2e9, 1.3e9, 1.5e9], [5e9] * 5, ltd=2e9, eps=1.5)
    uni, p = run(f)
    assert uni == ["ABC"] and len(p) == 1 and p[0]["roePct"] >= 15


def test_rules_reject():
    assert run(fund([1e9, -1, 1e9, 1e9, 1.5e9], [5e9] * 5, ltd=0))[1] == []          # a losing year
    assert run(fund([2e9, 1.5e9, 1.4e9, 1.2e9, 1e9], [5e9] * 5, ltd=0))[1] == []      # shrinking earnings
    assert run(fund([1e9] * 4 + [1.1e9], [20e9] * 5, ltd=0))[1] == []                  # ROE ~5%
    assert run(fund([1e9] * 4 + [1.1e9], [5e9] * 5, ltd=9e9))[1] == []                 # debt > 3 years of earnings
    assert run(fund([1e9] * 4 + [1.1e9], [5e9] * 5, liab=9e9))[1] == []                # no debt tag, liabilities > equity
    assert run(fund([1e9] * 4 + [1.1e9], [5e9] * 5, ltd=0, eps=5.0))[1] == []          # EPS disagrees with share count
    assert run(fund([1e9] * 4 + [1.1e9], [5e9] * 5, ltd=0), price=1.0)[0] == []        # too small


def test_no_lookahead():
    # facts whose period ended after March 31 of the rebalance year are not used
    f = fund([1e9, 1.1e9, 1.2e9, 1.3e9, 1.5e9], [5e9] * 5, ltd=0, end="2023-12-31")
    f[2023]["ni"] = {1: (1.5e9, "2024-05-31")}
    assert run(f)[0] == []


def test_pick_ranks():
    ps = [{"symbol": s, "earningsYieldPct": ey, "beta": b} for s, ey, b in
          [("A", 10, 1.5), ("B", 8, 0.5), ("C", 6, 0.6), ("D", 4, 2.0)]]
    p = BR.pick(ps)
    assert p["buffett10"][:2] == ["A", "B"] and p["buffett_safe"][0] == "B"


def test_hold_and_summary():
    adj = {"X": {"2020-06": 10, "2020-07": 11, "2020-08": 12}, "Y": {"2020-06": 10, "2020-07": 9}}
    c = BR.hold(adj, ["X", "Y"], "2020-06", "2020-08")
    assert c[0] == ("2020-07", 1.0) and abs(c[1][1] - (1.2 + 0.9) / 2) < 1e-9  # Y keeps its last price
    s = BR.summarize(c, 2 / 12)
    assert s["totalPct"] == 5.0


def test_paper_open_mark_rebalance():
    led = {"baskets": {}}
    picks = {"buffett10": ["A", "B"], "buffett_safe": ["B"]}
    closes = {"A": ("d1", 10.0), "B": ("d1", 20.0), "SPY": ("d1", 100.0)}
    BP.update(led, picks, "2026-06", closes)
    b = led["baskets"]["buffett10"]
    assert b["invested"] == 50 and abs(b["pnlUsd"] + 0.03) < 0.02
    BP.update(led, picks, "2026-06", {"A": ("d2", 11.0), "B": ("d2", 20.0), "SPY": ("d2", 100.0)})
    assert b["pnlUsd"] > 2 and b["vsSpyUsd"] > 2 and not b["rebalances"]
    BP.update(led, {"buffett10": ["C"], "buffett_safe": ["B"]}, "2027-06", {"C": ("d3", 5.0), "A": ("d3", 11.0), "B": ("d3", 20.0), "SPY": ("d3", 100.0)})
    assert list(b["holdings"]) == ["C"] and len(b["rebalances"]) == 1 and b["invested"] == 50


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("buffett tests ok")
