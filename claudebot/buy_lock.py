#!/usr/bin/env python3
"""Is the risk governor refusing every new buy right now? (2026-12-22)

PR #139 made governor.check deny all live buys ("Live admission locked"). The planners, gate and audit did
not know, so the desks looked live, the gate kept waking full runs for buys that could not happen, and the
Dip planner could sell the VOO park to fund a buy the governor would then deny.

This only ASKS the governor. It cannot lift the lock, and it follows it by itself if the lock changes.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import governor  # noqa: E402

MARK = "Live admission locked"


def locked():
    """True when the governor's reasons for a sample buy include the global lock."""
    try:
        r = governor.check({"desk": "dip", "side": "buy", "symbol": "SPY", "usd": 1, "accountNickname": governor.HARD["account"],
                            "accountValue": 100, "buyingPower": 100, "quoteAgeSec": 0})
        return any(MARK in x for x in r["reasons"])
    except Exception:  # noqa: BLE001
        return False   # unknown: change nothing here; the governor still decides every order


if __name__ == "__main__":
    print("locked" if locked() else "open")
