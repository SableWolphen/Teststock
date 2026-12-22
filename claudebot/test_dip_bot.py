"""Dip desk scenarios. Run: python claudebot/test_dip_bot.py"""
import importlib.util, os, copy
spec = importlib.util.spec_from_file_location("db", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dip_bot.py"))
db = importlib.util.module_from_spec(spec); spec.loader.exec_module(db)
cfg = db.load(db.CONFIG); cfg["enabled"] = True; [e.update(enabled=False) for e in (cfg.get("edges") or {}).values()]; cfg["symbols"] = ["SPY", "QQQ"]; cfg["risk"]["reserveForOptionsUsd"] = 86; cfg["risk"]["maxOpenPositions"] = 3; cfg["risk"]["deployAllCash"] = False; cfg["risk"]["positionUsd"] = 25; cfg["risk"]["positionPctOfAccount"] = 20; cfg["risk"]["park"] = {"enabled": False, "symbol": "VOO", "minUsd": 2}   # scenarios below test the fixed-size, reserve and 3-position rules
up = [600 + i * 0.6 for i in range(220)]                 # steady uptrend, last close ~731
dip = up[:-3] + [up[-3] - 6, up[-3] - 13, up[-3] - 20]  # three down days, still above the 200d SMA
LED = {"open": None, "trades": [], "runs": []}
NOW_W = "2026-11-04T20:14:00Z"   # 14:14 CT
F = {"now": NOW_W, "marketOpen": True, "accountValue": 117, "buyingPower": 112, "symbols": {"SPY": {"price": dip[-1] - 2, "closes": dip, "heldQty": 0}, "QQQ": {"price": up[-1] + 1, "closes": up, "heldQty": 0}}}
def act(f=F, l=LED): return db.plan(copy.deepcopy(f), cfg, copy.deepcopy(l))["actions"][0]
a = act(); assert a["do"] == "buy" and a["symbol"] == "SPY" and a["dollarAmount"] == "25.00", a
assert act({**F, "now": "2026-11-04T16:14:00Z"})["do"] == "buy"                           # all-day buys (board 2026-11-06)
assert act({**F, "now": "2026-11-04T14:35:00Z"})["do"] == "none"                          # 8:35 CT: before the buy window
assert act({**F, "buyingPower": 20})["do"] == "none"
assert act({**F, "marketOpen": False})["reason"] == "market closed"
down = [900 - i for i in range(220)]
assert act({**F, "symbols": {"SPY": {"price": down[-1] - 5, "closes": down, "heldQty": 0}, "QQQ": F["symbols"]["QQQ"]}})["do"] == "none"   # below 200d: no buy
pos = {"symbol": "SPY", "entryPrice": 700.0, "usd": 25.0, "enteredAt": "2026-11-03T20:14:00Z"}
L2 = {**LED, "open": pos}
S = lambda px, q=0.0357: {**F, "symbols": {"SPY": {"price": px, "closes": dip, "heldQty": q}}}
a = act(S(740), L2); assert a["do"] == "sell" and a["reason"] == "bounce" and a["quantity"] == "0.035700", a
a = act({**S(660), "now": "2026-11-04T16:14:00Z"}, L2); assert a["do"] == "sell" and a["reason"] == "stop", a
assert act({**S(690), "now": "2026-11-04T16:14:00Z"}, L2)["do"] != "sell"                 # 10:14 CT, below the 5-day average: hold
a = act({**S(740), "now": "2026-11-04T16:14:00Z"}, L2); assert a["do"] == "sell" and a["reason"] == "bounce", a   # hourly bounce sells (board 2026-11-06)
assert act(S(660), {**LED, "open": {**pos, "enteredAt": "2026-11-04T20:10:00Z"}})["do"] != "sell"   # no same-day exits
assert act(S(700, 0), L2)["do"] == "record_broker_close"
a = act({**S(705), "now": "2026-11-18T20:14:00Z"}, {**LED, "open": {**pos, "entryPrice": 720.0}}); assert a["do"] == "sell" and a["reason"] in ("time", "bounce"), a
assert float(act(S(740, 1.5), L2)["quantity"]) <= 25 / 700 + 1e-6                        # never sells more than it bought
# multiple positions (board 2026-11-02): one per ETF, up to the cap, options cash reserve kept
db.options_open = lambda: False
Q = {**F, "symbols": {"SPY": {**F["symbols"]["SPY"], "heldQty": 0.0357}, "QQQ": {"price": dip[-1] - 2, "closes": dip, "heldQty": 0}}}
a = act(Q, {**LED, "positions": [{**pos, "enteredAt": "2026-11-04T20:10:00Z"}]}); assert a["do"] == "buy" and a["symbol"] == "QQQ", a   # skips held SPY
assert "holding SPY" in act({**Q, "buyingPower": 100}, {**LED, "positions": [{**pos, "enteredAt": "2026-11-04T20:10:00Z"}]})["reason"]   # 100-25 < 86 reserve
db.options_open = lambda: True
assert act({**Q, "buyingPower": 40}, {**LED, "positions": [{**pos, "enteredAt": "2026-11-04T20:10:00Z"}]})["do"] == "buy"   # spread already open: no reserve
full = [{**pos, "symbol": s_, "enteredAt": "2026-11-04T20:10:00Z"} for s_ in ("SPY", "QQQ", "DIA")]
Qf = {**Q, "symbols": {s_: {"price": dip[-1] - 2, "closes": dip, "heldQty": 0.0357} for s_ in ("SPY", "QQQ", "DIA")}}
assert "limit" in act(Qf, {**LED, "positions": full})["reason"]
a = act({**S(740), "symbols": {"SPY": {"price": 740, "closes": dip, "heldQty": 0.0357}}}, {**LED, "positions": [pos]}); assert a["do"] == "sell" and a["symbol"] == "SPY", a
# size grows with the account: 20% of value, never below $25, cash reserve still applies
db.options_open = lambda: True
a = act({**F, "accountValue": 500, "buyingPower": 480}); assert a["do"] == "buy" and a["dollarAmount"] == "100.00", a
a = act({**F, "accountValue": 117, "buyingPower": 112}); assert a["dollarAmount"] == "25.00", a
db.options_open = lambda: False
assert act({**F, "accountValue": 500, "buyingPower": 150})["do"] == "none"     # 150-100 < 86 reserve
# board order: deploy all free cash across today's signals
cfg["risk"]["deployAllCash"] = True; cfg["risk"]["reserveForOptionsUsd"] = 0; db.options_open = lambda: True
a = act(); assert a["do"] == "buy" and a["symbol"] == "SPY" and a["dollarAmount"] == "25.00", a                  # one signal: all cash minus $1
both = {**F, "symbols": {"SPY": F["symbols"]["SPY"], "QQQ": {"price": dip[-1] - 2, "closes": dip, "heldQty": 0}}}
a = act(both); assert a["dollarAmount"] == "25.00" and a["symbol"] == "SPY", a                                       # two signals: split
assert act({**F, "buyingPower": 1.5})["do"] == "none"                                                               # nothing left to spend
lost = {**LED, "trades": [{"pnlUsd": -1.0}] * 3}
a = act(F, lost); assert a["dollarAmount"] == "25.00" and "loss brake" in a["why"], a                                # 3 losses in a row: small size
# all-cash policy cannot override the hard 20-25% position ceiling
assert float(act(F)["dollarAmount"]) <= 25.0
assert act({**F, "buyingPower": 24})["do"] == "none"
assert act({**F, "buyingPower": 0})["do"] == "none"
assert act({**F, "accountValue": 500, "buyingPower": 480})["dollarAmount"] == "100.00"
assert act({**F, "accountValue": 0, "buyingPower": 100})["do"] == "none"
assert act({**F, "accountValue": 117, "buyingPower": float("nan")})["do"] == "none"
# news veto: a skipped symbol is never bought this run
db.options_open = lambda: True
a = act({**F, "skip": ["SPY"]}); assert a["do"] != "buy" or a["symbol"] != "SPY", a
# small account (board 2026-11-19 "always be trading"): $5 minimum, 25% of the account, so ~$23 free cash still buys
cfg["risk"].update(positionUsd=5, positionPctOfAccount=25, deployAllCash=True)
a = act({**F, "accountValue": 81.1, "buyingPower": 22.71}); assert a["do"] == "buy" and a["dollarAmount"] == "20.26", a
assert act({**F, "accountValue": 81.1, "buyingPower": 4})["do"] == "none"
# park the idle cash in VOO (board 2026-11-20 "make as much money as possible by holding")
cfg["risk"]["park"]["enabled"] = True
NOD = {**F, "symbols": {"SPY": {"price": up[-1] + 1, "closes": up, "heldQty": 0}, "QQQ": F["symbols"]["QQQ"]}}   # no dip today
a = act({**NOD, "buyingPower": 30, "accountValue": 80}); assert a["do"] == "buy_park" and a["symbol"] == "VOO" and a["dollarAmount"] == "29.00", a
assert act({**NOD, "buyingPower": 2.5})["do"] == "none"                                   # too little to park
assert act({**NOD, "marketOpen": False})["reason"] == "market closed"
PK = {**LED, "park": {"symbol": "VOO", "qty": 0.1, "costUsd": 60.0, "avgPrice": 600.0, "since": "2026-11-03T20:14:00Z"}}
assert act({**F, "buyingPower": 3, "accountValue": 80}, PK)["do"] == "need_symbol"         # needs the park's price first
FP = {**F, "buyingPower": 3, "accountValue": 80, "symbols": {**F["symbols"], "VOO": {"price": 610, "heldQty": 0.1}}}
a = act(FP, PK); assert a["do"] == "sell_park" and a["quantity"] == "0.100000", a          # a dip needs the cash: sell the park first
a = act({**FP, "buyingPower": 64, "symbols": {**FP["symbols"], "VOO": {"price": 610, "heldQty": 0}}}, {**LED}); assert a["do"] == "buy" and a["symbol"] == "SPY", a
# loss limits (board 2026-12-11): the live planner proposes no buys and no park sale while braked
_brk = {"brakeUntil": "2099-01-01", "brakeReason": "test"}
_a = db.plan(copy.deepcopy(FP), cfg, copy.deepcopy(PK), _brk)["actions"][0]; assert _a["do"] == "none" and "loss limits" in _a["reason"], _a
_a = db.plan(copy.deepcopy({**NOD, "buyingPower": 30, "accountValue": 80}), cfg, copy.deepcopy(LED), _brk)["actions"][0]; assert _a["do"] == "none", _a
_a = db.plan(copy.deepcopy(FP), cfg, copy.deepcopy(PK), {})["actions"][0]; assert _a["do"] == "sell_park", _a   # no brake: unchanged
print("all dip desk scenarios pass")

# partial sale (board trim to 25%): the sold part becomes a finished trade, the rest stays open at its cost
import tempfile, json as _j
with tempfile.TemporaryDirectory() as _d:
    _orig = db.LEDGER; db.LEDGER = _d + "/l.json"
    _j.dump({"positions": [{"symbol": "DIA", "entryPrice": 500.0, "usd": 100.0, "pctOfAccount": 90, "rule": "double7", "enteredAt": "2026-11-06T15:00:00Z"}], "trades": [], "runs": []}, open(db.LEDGER, "w"))
    assert db.main(["trim", "--symbol", "DIA", "--price", "510", "--qty", "0.15", "--account-value", "110", "--reason", "trim"]) == 0
    _l = _j.load(open(db.LEDGER)); _p = _l["positions"][0]; _t = _l["trades"][0]
    assert _p["usd"] == 25.0 and _t["usd"] == 75.0 and _t["pnlUsd"] == 1.5 and _t["partial"] is True and _p["pctOfAccount"] == round(100 * 0.05 * 510 / 110, 1)
    assert db.main(["trim", "--symbol", "DIA", "--price", "510", "--qty", "0.05", "--account-value", "110", "--reason", "x"]) == 2   # cannot trim the whole position
    db.LEDGER = _orig
print("trim ok")

# 2026-12-12: sizing never rounds past the governor's hard 25% ceiling (Dec 9 and Dec 11 buys were denied for 1 cent)
import governor as _gv
for _av in (67.07, 65.63, 66.02, 81.1, 117.33):
    _a = act({**F, "accountValue": _av, "buyingPower": 200})
    if _a["do"] == "buy":
        _u = float(_a["dollarAmount"])
        assert _u <= _av * _gv.HARD["dip.maxPctOfAccount"] / 100, (_av, _u)

# CEO 2026-12-13: an edge rule past its auto-rollback point (10+ live trades, PF < 1.0) proposes no new buy,
# even before edge_promote.py switches it off after the close. Other rules and exits are unaffected.
db.options_open = lambda: True
_ec = copy.deepcopy(cfg); _ec["risk"]["park"] = {"enabled": False}; _ec["edges"] = {"double7": {"enabled": True, "k": 7, "maxHoldDays": 10, "symbols": ["DIA"]}}
_EF = {**F, "symbols": {"SPY": {"price": up[-1] + 1, "closes": up, "heldQty": 0}, "QQQ": {"price": up[-1] + 1, "closes": up, "heldQty": 0},
                        "DIA": {"price": dip[-1] - 2, "closes": dip, "heldQty": 0}}}
def _eact(trades): return db.plan(copy.deepcopy(_EF), _ec, {"open": None, "trades": trades, "runs": []})["actions"][0]
_t = lambda pnl, rule="double7": {"rule": rule, "pnlUsd": pnl, "symbol": "XLF", "enteredAt": "2026-11-20T15:00:00Z", "exitedAt": "2026-11-21T15:00:00Z"}
_a = _eact([]); assert _a["do"] == "buy" and _a["symbol"] == "DIA" and _a["rule"] == "double7", _a          # edge buys normally
_a = _eact([_t(-1)] * 9); assert _a["do"] == "buy", _a                                                    # 9 trades: too few to roll back
_a = _eact([_t(-1)] * 6 + [_t(1)] * 4); assert _a["do"] == "none" and "double7 rolled back" in _a["reason"], _a   # 10 trades, PF 0.67
_a = _eact([_t(-1)] * 5 + [_t(1.2)] * 5); assert _a["do"] == "buy", _a                                     # 10 trades, PF 1.2: still live
_a = _eact([_t(-1, "down3")] * 12); assert _a["do"] == "buy", _a                                           # another rule's losses do not count
_a = _eact([_t(0)] * 10); assert _a["do"] == "none", _a                                                     # 10 flat trades: PF 0, rolled back
assert db.edge_rollback_due({"trades": [_t(-1)] * 10}, "double7") and not db.edge_rollback_due({}, "double7")
print("edge rollback guard ok")

# 2026-12-22: the $25 options reserve follows the live options-buying desk, not only the (paper) spread desk
with tempfile.TemporaryDirectory() as _d:
    _m = importlib.util.module_from_spec(spec); spec.loader.exec_module(_m)
    _m.OPTIONS_LEDGER, _m.OPTBUY_LEDGER, _m.OPTBUY_CONFIG = (_d + x for x in ("/s.json", "/l.json", "/c.json"))
    def _w(enabled=True, held=()):
        _j.dump({"mode": "paper", "open": None}, open(_m.OPTIONS_LEDGER, "w")); _j.dump({"positions": list(held)}, open(_m.OPTBUY_LEDGER, "w"))
        _j.dump({"enabled": enabled, "risk": {"pauseBelowAccountValueUsd": 60}}, open(_m.OPTBUY_CONFIG, "w"))
    _r = {"minBuyingPowerAfterUsd": 1, "reserveForOptionsUsd": 25}
    _w(); assert _m.cash_reserve(_r, 66) == 25                       # on and flat: keep $25
    assert _m.cash_reserve(_r, 58) == 1                              # under the options desk's floor: it can't buy, hold nothing back
    _w(held=[{"id": "x"}]); assert _m.cash_reserve(_r, 66) == 1      # holding its one option
    _w(enabled=False); assert _m.cash_reserve(_r, 66) == 1           # desk off
    # Dec 21 replay: $26 cash + $24 of VOO must sell VOO for the dip buy, not spend the options cash
    _w(); _c = copy.deepcopy(cfg); _c["risk"].update(reserveForOptionsUsd=25); _c["risk"]["park"].update(enabled=True, keepCashUsd=26)
    _P = {**LED, "park": {"symbol": "VOO", "qty": 0.0357, "costUsd": 23.8, "avgPrice": 667.0}}
    _f = {**F, "accountValue": 66.2, "buyingPower": 26, "symbols": {**F["symbols"], "VOO": {"price": 667, "heldQty": 0.0357}}}
    _a = _m.plan(copy.deepcopy(_f), _c, _P)["actions"][0]; assert _a["do"] == "sell_park", _a
    _a = _m.plan({**copy.deepcopy(_f), "buyingPower": 49.8}, _c, {**LED, "park": None})["actions"][0]
    assert _a["do"] == "buy" and 49.8 - float(_a["dollarAmount"]) >= 25, _a
    _a = _m.plan({**copy.deepcopy(_f), "buyingPower": 9.46}, _c, _P)["actions"][0]; assert _a["do"] == "none" and "options desk" in _a["reason"], _a
print("options cash reserve ok")
