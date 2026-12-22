"""Tests for the gap-down desk (built OFF), its governor checks and the live-timing paper variant."""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gap_bot as gb  # noqa: E402
import governor as g  # noqa: E402
import importlib.util  # noqa: E402
_sp = importlib.util.spec_from_file_location("dtb", os.path.join(os.path.dirname(os.path.abspath(__file__)), "daytrade_backtest.py"))
dtb = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(dtb)

cfg0 = gb.load(gb.CONFIG)
assert cfg0["enabled"] is False and not cfg0.get("boardApproval"), "the desk must ship switched off"
cfg = copy.deepcopy(cfg0); cfg["enabled"] = True; cfg["boardApproval"] = {"approvalId": "test"}
NOW = "2026-12-14T14:44:00Z"   # Monday 9:44 ET
SY = {"SMH": {"open": 279.0, "prevClose": 284.0, "price": 280.0, "heldQty": 0}, "SPY": {"open": 680, "prevClose": 681, "price": 680, "heldQty": 0}}
F = {"now": NOW, "accountValue": 65.0, "buyingPower": 20.0, "symbols": SY}
LED = {"open": None, "trades": []}
act = lambda f=F, l=LED, c=cfg, rs=None: gb.plan(copy.deepcopy(f), c, copy.deepcopy(l), rs)["actions"][0]

assert act(c=cfg0)["do"] == "none"                                                  # shipped config: off
a = act(); assert a["do"] == "buy" and a["symbol"] == "SMH" and a["dollarAmount"] == "16.25" and a["target"] == 284.0 and a["stopPrice"] == 277.2, a
assert act({**F, "buyingPower": 5})["dollarAmount"] == "4.00"                         # leaves $1
assert act({**F, "buyingPower": 1.5})["do"] == "none"
assert act({**F, "now": "2026-12-14T16:00:00Z"})["do"] == "none"                     # 11:00 ET: past the buy window
assert act({**F, "symbols": {**SY, "SMH": {**SY["SMH"], "price": 284.5}}})["do"] == "none"   # already back above yesterday's close
assert act(l={"open": None, "trades": [{"day": "2026-12-14"}]})["do"] == "none"       # one trade a day
assert act(rs={"brakeUntil": "2099-01-01"})["do"] == "none"                           # loss limits block entries
POS = {"open": {"symbol": "SMH", "entryPrice": 280.0, "qty": 0.058, "usd": 16.25, "target": 284.0, "stopPrice": 277.2, "enteredAt": NOW}, "trades": []}
H = lambda px, held=0.058: {**F, "symbols": {"SMH": {**SY["SMH"], "price": px, "heldQty": held}}}
assert act({**H(279), "now": "2026-12-14T16:14:00Z"}, POS)["do"] == "none"           # holding
a = act({**H(277.0), "now": "2026-12-14T16:14:00Z"}, POS); assert a["do"] == "sell" and a["reason"] == "stop", a
a = act({**H(284.1), "now": "2026-12-14T16:14:00Z"}, POS); assert a["reason"] == "target", a
a = act({**H(279), "now": "2026-12-14T20:44:00Z"}, POS); assert a["reason"] == "time", a           # 15:44 ET last run
a = act({**H(279), "now": "2026-12-15T14:44:00Z"}, POS); assert a["reason"] == "time", a           # never overnight
assert act({**H(277.0, 0), "now": "2026-12-14T16:14:00Z"}, POS)["do"] == "reconcile"
a = act({**H(277.0), "now": "2026-12-14T16:14:00Z"}, POS, rs={"brakeUntil": "2099-01-01"}); assert a["do"] == "sell", a   # exits never braked

# governor
DATA = {"claudebot/gap_config.json": cfg0, "docs/data/claudebot-gap-ledger.json": {"open": None}}
L = lambda rel, d=None: DATA.get(rel, d)
B = {"accountNickname": "MCP", "accountValue": 65, "buyingPower": 20, "quoteAgeSec": 5, "now": "2026-12-14T14:44:00Z"}
chk = lambda **kw: g.check({**B, **kw}, L)
assert chk(desk="gap", side="buy", symbol="SMH", usd=16)["allow"] is False          # off
DATA["claudebot/gap_config.json"] = cfg
decision = chk(desk="gap", side="buy", symbol="SMH", usd=16)
assert not decision["allow"] and decision["reasons"] == ["Live admission locked: research only; no new exposure"]
assert chk(desk="gap", side="buy", symbol="TSLA", usd=16)["allow"] is False
assert chk(desk="gap", side="buy", symbol="SMH", usd=17)["allow"] is False          # above 25% of $65
assert chk(desk="gap", side="buy", symbol="SMH", usd=16, buyingPower=16.5)["allow"] is False   # leaves under $1
DATA["docs/data/claudebot-gap-ledger.json"] = POS
assert chk(desk="gap", side="buy", symbol="SPY", usd=10)["allow"] is False          # one at a time
assert chk(desk="gap", side="sell", symbol="SMH", quantity="0.058")["allow"]
assert chk(desk="gap", side="sell", symbol="SMH", quantity="0.1")["allow"] is False
assert chk(desk="gap", side="sell", symbol="SPY", quantity="0.01")["allow"] is False

# live-timing simulation: 9:45 entry, stop/target only at hourly checks, 15:45 sell
ET = dtb.ET
def bars(prices, day="2026-12-14"):
    t0 = datetime(2026, 12, 14, 9, 30, tzinfo=ET)
    return [{"t": (t0 + timedelta(minutes=5 * i)).astimezone(timezone.utc), "o": p, "h": p, "l": p, "c": p, "v": 1000} for i, p in enumerate(prices)]
P = [99.0] * 78                                                       # 9:30-15:55, gap -1% vs 100
t = dtb.simulate("gaplive", {"gap": 1.0, "stop": 1.0}, bars(P), 100.0); assert t and t["reason"] == "time" and t["entry"] == 99.0, t
P2 = list(P); P2[4] = 97.0                                            # 9:50 dips below the stop, recovers before the 10:45 check
t = dtb.simulate("gaplive", {"gap": 1.0, "stop": 1.0}, bars(P2), 100.0); assert t["reason"] == "time", t   # hourly checks miss it
P3 = list(P); P3[15:] = [97.5] * (78 - 15)                            # 10:45 check sees 97.5: stop, fills below 98.01
t = dtb.simulate("gaplive", {"gap": 1.0, "stop": 1.0}, bars(P3), 100.0); assert t["reason"] == "stop" and t["exit"] == 97.5, t
P4 = list(P); P4[21:] = [100.2] * (78 - 21)                           # back above yesterday's close by the 11:15 check
t = dtb.simulate("gaplive", {"gap": 1.0, "stop": 1.0}, bars(P4), 100.0); assert t["reason"] == "target", t
assert dtb.simulate("gaplive", {"gap": 1.0, "stop": 1.0}, bars([99.5] * 78), 100.0) is None   # only -0.5%

# go-live check
mk = lambda n_days, per_day, r: {"strategies": {"gaplive": {"trades": [{"day": f"2026-12-{d:02d}", "retPct": r} for d in range(1, n_days + 1) for _ in range(per_day)]}}}
BT = {"all": [{"strategy": "gaplive", "test": {"avgTradePct": 0.2}}]}
assert gb.ready(mk(10, 3, 0.5), BT, cfg0)["passes"] is False                        # only 10 days
assert gb.ready(mk(25, 2, 0.5), BT, cfg0)["checks"]["20+ trading days with trades"]
assert gb.ready({}, {}, cfg0)["passes"] is False
print("gap desk tests passed")
