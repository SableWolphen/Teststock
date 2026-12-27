#!/usr/bin/env python3
"""The governor's global buy lock is visible to the planner, gate and audit; exits are never affected."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buy_lock, dip_bot, gate, governor

real = governor.check
governor.check = lambda o: {"allow": False, "reasons": ["Live admission locked: research only; no new exposure"]}
assert buy_lock.locked()
governor.check = lambda o: {"allow": False, "reasons": ["market is closed (regular hours only)"]}
assert not buy_lock.locked()          # another denial is not the lock
governor.check = real

cfg = dip_bot.load(dip_bot.CONFIG)
# This test exercises the desk when enabled, independent of the live risk-pause switch.
# Only the in-memory fixture is changed; never modify the deployed configuration.
cfg["enabled"] = True
dip_bot.optbuy_waiting = lambda: False      # independent of whether the options desk is switched on
dip_bot.options_open = lambda: True        # deterministic reserve; no dependency on the live ledger
NOW = "2026-12-22T17:30:00Z"
up = [100 + i * 0.1 for i in range(250)]
def facts(bp, sig=True, held=None):
    s = {x: {"price": 125.0, "closes": up, "heldQty": 0} for x in set(cfg["symbols"]) | {y for e in cfg["edges"].values() for y in e["symbols"]}}
    if sig:
        s["SPY"] = {"price": 118.0, "closes": up, "heldQty": 0}      # sharp dip, still above the 200-day average
    s["VOO"] = {"price": 600.0, "closes": up, "heldQty": 0.05}
    s.update(held or {})
    return {"now": NOW, "marketOpen": True, "accountValue": 66.0, "buyingPower": bp, "symbols": s}
park = {"positions": [], "trades": [], "park": {"symbol": "VOO", "qty": 0.05, "costUsd": 30, "avgPrice": 600}}
do = lambda f, led, lock: dip_bot.plan(f, cfg, led, {}, lock)["actions"][0]["do"]
assert do(facts(10), park, False) == "sell_park"
assert do(facts(10), park, True) == "none"                            # the bug: VOO sold for a buy that is denied
assert do(facts(60), park, False) == "buy" and do(facts(60), park, True) == "none"
cfg["enabled"] = False
assert do(facts(60), park, False) == "none"                         # disabled desk must stay disabled
stop = {"positions": [{"symbol": "XLP", "entryPrice": 87.0, "usd": 16.0, "rule": "double7", "enteredAt": "2026-12-21T14:47:00Z"}], "trades": []}
low = {"XLP": {"price": 80.0, "closes": up, "heldQty": 0.2}}
assert do(facts(20, held=low), stop, True) == "sell"                  # exits always run

R = ["options desk: dip signal on MANU, ONT", "Dip desk: buy SPY (x)", "crypto trend desk: ETH above its 50-day average (buy check)",
     "Dip desk: sell XLP (stop)", "crypto trend desk: ETH closed below its average (sell)", "options-buying desk holds an option (manage its exit)",
     "Dip holding: XLP near its stop ($1 vs $1)", "options signal check failed (x); full run checks live"]
assert gate.drop_locked_buys(R, True) == (R[3:], R[:3])
assert gate.drop_locked_buys(R, False) == (R, [])
print("buy lock tests passed")
