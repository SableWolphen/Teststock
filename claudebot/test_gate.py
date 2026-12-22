#!/usr/bin/env python3
"""Smarter gate (board 2026-12-20): a held Dip position asks for a full Robinhood run only at the opening
and closing checks, or when it is close to its sell level, its stop or its time limit. Anything missing or
unknown fails safe (asks for the run). Run: python claudebot/test_gate.py"""
import importlib.util, os
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sp = importlib.util.spec_from_file_location("gate", os.path.join(HERE, "gate.py"))
gate = importlib.util.module_from_spec(sp); sp.loader.exec_module(gate)

HELD = [{"symbol": "XLV", "rule": "double7", "entryPrice": 178.288}]


def row(**kw):
    r = {"symbol": "XLV", "rule": "double7", "lastPrice": 178.08, "sellAt": {"price": 179.47, "orHigher": True},
         "stopPrice": 169.37, "timeLimit": "2026-12-29", "boughtThisSession": False}
    r.update(kw)
    return r


def at(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)


MID = at("2026-12-22T17:14:00Z")      # Tue 11:14 CT, mid-session
n = 0


def check(name, got, want_needed, contains=None):
    global n
    assert bool(got) == want_needed, f"{name}: expected needed={want_needed}, got {got}"
    if contains:
        assert any(contains in r for r in got), f"{name}: no reason containing {contains!r} in {got}"
    n += 1


# quiet mid-session holding: the run can stop at the gate
check("quiet", gate.holding_reasons(HELD, [row()], MID, True), False)
# opening and closing checks
check("open 8:44", gate.holding_reasons(HELD, [row()], at("2026-12-22T14:44:00Z"), True), True, "opening check")
check("9:44 quiet", gate.holding_reasons(HELD, [row()], at("2026-12-22T15:44:00Z"), True), False)
check("2:14 quiet", gate.holding_reasons(HELD, [row()], at("2026-12-22T20:14:00Z"), True), False)
check("2:44 close", gate.holding_reasons(HELD, [row()], at("2026-12-22T20:44:00Z"), True), True, "closing check")
check("1:14 quiet", gate.holding_reasons(HELD, [row()], at("2026-12-22T19:14:00Z"), True), False)
# Christmas Eve closes at noon CT: the 11:14 run is the closing check
check("Dec 24 11:14", gate.holding_reasons(HELD, [row()], at("2026-12-24T17:14:00Z"), True), True, "closing check")
# near the sell level / stop, time limit
check("near sell", gate.holding_reasons(HELD, [row(lastPrice=179.10)], MID, True), True, "near its sell level")
check("at sell", gate.holding_reasons(HELD, [row(lastPrice=179.60)], MID, True), True, "near its sell level")
check("near stop", gate.holding_reasons(HELD, [row(lastPrice=169.80)], MID, True), True, "near its stop")
check("below stop", gate.holding_reasons(HELD, [row(lastPrice=160.0)], MID, True), True, "near its stop")
check("time limit", gate.holding_reasons(HELD, [row(timeLimit="2026-12-22")], MID, True), True, "time limit")
# fail safe
check("no outlook", gate.holding_reasons(HELD, None, MID, True, "boom"), True, "outlook unavailable")
check("missing row", gate.holding_reasons(HELD, [], MID, True), True, "unavailable")
check("no price", gate.holding_reasons(HELD, [row(lastPrice=None)], MID, True), True, "unavailable")
check("odd rule", gate.holding_reasons(HELD, [row(rule="mystery")], MID, True), True, "not modelled")
# bought today: sell checks start tomorrow
check("bought today", gate.holding_reasons(HELD, [row(boughtThisSession=True, lastPrice=179.9)], MID, True), False)
# market closed or nothing held: never asks
check("closed", gate.holding_reasons(HELD, [row(lastPrice=179.9)], MID, False), False)
check("flat", gate.holding_reasons([], [], MID, True), False)
# scheduled checks are tagged so the gate does not fire an extra Claude run for them
assert all(r.startswith(gate.SCHEDULED) for r in gate.holding_reasons(HELD, [row()], at("2026-12-22T14:44:00Z"), True))
n += 1

# Repeat buy signals the last full run already passed on wait up to RECHECK_MIN; nothing else waits.
NOW = at("2026-12-22T17:14:00Z")
RUN = at("2026-12-22T16:14:00Z")          # last full run an hour ago
OPT, BUY = "options desk: dip signal on BTAL", "Dip desk: buy XLE (XLE double7 signal)"
SELL, NEAR = "Dip desk: sell XLV (7-day high)", "Dip holding: XLV near its stop ($170.00 vs $169.37)"
old = {"opt:BTAL": "2026-12-22T15:20:00Z", "dip:XLE": "2026-12-22T15:20:00Z"}
keep, wait, since = gate.throttle([OPT, BUY, SELL, NEAR], old, RUN, NOW)
assert wait == [OPT, BUY] and keep == [SELL, NEAR], (keep, wait); n += 1
assert since["opt:BTAL"] == "2026-12-22T15:20:00Z" and since["dip:XLE"] == "2026-12-22T15:20:00Z"; n += 1
# a signal that appeared after the last full run is checked at once
keep, wait, _ = gate.throttle([OPT], {"opt:BTAL": "2026-12-22T16:40:00Z"}, RUN, NOW)
assert keep == [OPT] and not wait; n += 1
# a brand-new signal (not in the previous gate) is checked at once
keep, wait, since = gate.throttle([OPT], {}, RUN, NOW)
assert keep == [OPT] and since["opt:BTAL"].startswith("2026-12-22T17:14"); n += 1
# after RECHECK_MIN the same signal gets a full run again
keep, wait, _ = gate.throttle([OPT], old, RUN, at("2026-12-22T18:14:00Z"))
assert keep == [OPT] and not wait; n += 1
# no record of any full run: never waits
keep, wait, _ = gate.throttle([OPT], old, None, NOW)
assert keep == [OPT]; n += 1
# last full run = newest ledger run time; broken or empty ledgers are ignored
assert gate.last_full_run([{"runs": [{"t": "2026-12-22T16:14:00Z"}]}, {"runs": [{"t": "2026-12-22T15:14:00Z"}]}, {}, None, {"runs": [{"t": "junk"}]}]) == RUN; n += 1
assert gate.last_full_run([{}, {"runs": []}]) is None; n += 1
# a list that gains a symbol: the newcomer gets a full run, a list that loses one still waits
keep, wait, _ = gate.throttle(["options desk: dip signal on BTAL, MANU"], old, RUN, NOW)
assert keep and not wait; n += 1
keep, wait, _ = gate.throttle(["options desk: dip signal on BTAL"], {**old, "opt:MANU": "2026-12-22T15:00:00Z"}, RUN, NOW)
assert wait and not keep; n += 1
# just outside the 0.3% bands: the run can wait
check("not near sell", gate.holding_reasons(HELD, [row(lastPrice=178.80)], MID, True), False)
check("not near stop", gate.holding_reasons(HELD, [row(lastPrice=170.20)], MID, True), False)
# a signal that flickered off for one check keeps its first-seen time for the session; yesterday's is forgotten
_, _, since = gate.throttle([], old, RUN, NOW)
assert since == old; n += 1
_, _, since = gate.throttle([], {"opt:BTAL": "2026-12-21T15:20:00Z"}, RUN, NOW)
assert since == {}; n += 1
print(f"test_gate: {n} checks passed")
