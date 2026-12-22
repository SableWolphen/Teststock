"""Tests for the independent risk governor."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import governor as g  # noqa: E402

DATA = {
    "claudebot/dip_config.json": {"enabled": True, "symbols": ["SPY", "XLK"], "risk": {"positionUsd": 25, "positionPctOfAccount": 20, "maxOpenPositions": 2, "minBuyingPowerAfterUsd": 1},
                                  "edges": {"double7": {"enabled": False, "symbols": ["XLE"]}}},
    "docs/data/claudebot-dip-ledger.json": {"positions": [{"symbol": "XLK", "usd": 25, "entryPrice": 174.68}]},
    "claudebot/optbuy_config.json": {"enabled": False, "risk": {"maxPremiumUsd": 50, "maxPctOfAccount": 43}},
    "docs/data/claudebot-optbuy-ledger.json": {"open": None},
    "docs/data/claudebot-ledger.json": {"open": None},
}
L = lambda rel, d=None: DATA.get(rel, d)
NOW = "2026-11-03T20:14:00Z"   # Tuesday 2:14 PM CT
BASE = {"accountNickname": "MCP", "accountValue": 117, "buyingPower": 92, "quoteAgeSec": 10, "now": NOW}


def chk(**kw):
    return g.check({**BASE, **kw}, L)


assert "Live admission locked: research only; no new exposure" in chk(desk="dip", side="buy", symbol="SPY", usd=25)["reasons"]
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, accountNickname="Individual")["allow"] is False
assert chk(desk="dip", side="buy", symbol="TSLA", usd=25)["allow"] is False              # not approved
assert chk(desk="dip", side="buy", symbol="XLE", usd=25)["allow"] is False               # edge not enabled
assert chk(desk="dip", side="buy", symbol="XLK", usd=25)["allow"] is False   # duplicate holding
assert chk(desk="dip", side="buy", symbol="SPY", usd=float("nan"))["allow"] is False
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, buyingPower=float("nan"))["allow"] is False
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, quoteAgeSec=float("nan"))["allow"] is False
assert chk(desk="dip", side="buy", symbol="SPY", usd=60)["allow"] is False               # above cap
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, quoteAgeSec=900)["allow"] is False   # stale
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, now="2026-11-03T23:00:00Z")["allow"] is False  # closed
assert chk(desk="dip", side="buy", symbol="SPY", usd=25, accountValue=40)["allow"] is False   # floor
assert chk(desk="dip", side="sell", symbol="XLK", quantity="0.143")["allow"]
assert chk(desk="dip", side="sell", symbol="XLK", quantity="0.143", quoteAgeSec=99999)["allow"]   # exits on stale data ok
assert chk(desk="dip", side="sell", symbol="XLK", quantity="nan")["allow"] is False
assert chk(desk="dip", side="sell", symbol="XLK", quantity="-1")["allow"] is False
assert chk(desk="dip", side="sell", symbol="XLK", quantity="1.0")["allow"] is False       # more than bought
assert chk(desk="dip", side="sell", symbol="KO", quantity="1")["allow"] is False          # board's shares
assert chk(desk="dip", side="sell", symbol="SPY", quantity="0.1")["allow"] is False       # not held
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=40, accountValue=400)["allow"] is False             # desk disabled
DATA["claudebot/optbuy_config.json"]["enabled"] = True
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=40, accountValue=400)["allow"] is False            # no gatekeeper verdict
GK = {"pass": True, "live": True}
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=40, gatekeeper=GK, accountValue=400)["reasons"] == ["Live admission locked: research only; no new exposure"]
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=40, gatekeeper={"pass": True, "live": False}, accountValue=400)["allow"] is False   # paper verdict
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=60, gatekeeper=GK, accountValue=400)["allow"] is False   # $60 is more than the free cash ($92 - $1 is fine, but the config cap applies here)
DATA["claudebot/optbuy_config.json"]["risk"]["maxPremiumUsd"] = 500                        # loosened config...
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=170, gatekeeper=GK, accountValue=400)["allow"] is False   # ...governor still says no (hard 40% of $400 = $160)
# board 2026-11-11: up to 3 options at once, never two on one stock, all together under 65% of the account
DATA["claudebot/optbuy_config.json"]["risk"].update({"maxPremiumUsd": 25, "maxPctOfAccount": 22, "maxOpenPositions": 3, "maxTotalPctOfAccount": 65})
_op = lambda s_, px: {"symbol": s_, "id": s_, "entryPrice": px}
DATA["docs/data/claudebot-optbuy-ledger.json"] = {"positions": [_op("F", 0.24)]}
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=24, gatekeeper=GK, accountValue=400)["reasons"] == ["Live admission locked: research only; no new exposure"]
assert chk(desk="optbuy", side="buy", symbol="F", usd=20, gatekeeper=GK, accountValue=400)["allow"] is False          # same stock twice
DATA["docs/data/claudebot-optbuy-ledger.json"] = {"positions": [_op("F", 0.24), _op("T", 0.24), _op("Q", 0.24)]}
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=10, gatekeeper=GK, accountValue=400)["allow"] is False        # a fourth
DATA["claudebot/optbuy_config.json"]["risk"]["maxOpenPositions"] = 9
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=10, gatekeeper=GK, accountValue=400)["allow"] is False        # hard limit of 3 holds even if the config says 9
DATA["docs/data/claudebot-optbuy-ledger.json"] = {"positions": [_op("F", 0.25), _op("T", 0.25)]}
DATA["claudebot/optbuy_config.json"]["risk"]["maxOpenPositions"] = 3
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=25, gatekeeper=GK, accountValue=100)["allow"] is False   # $50 + $25 held is above 40% for all options of $100
assert chk(desk="optbuy", side="sell", symbol="T", quantity="1")["allow"]                           # selling one the bot holds
DATA["docs/data/claudebot-optbuy-ledger.json"] = {"open": None}
assert chk(desk="spread", side="buy", symbol="SPY", usd=10)["allow"] is False
# park the idle cash in VOO (board 2026-11-20)
_saved = {k: DATA.get(k) for k in ("claudebot/dip_config.json", "docs/data/claudebot-dip-ledger.json")}
DATA["claudebot/dip_config.json"] = {**(DATA.get("claudebot/dip_config.json") or {}), "risk": {"park": {"enabled": True, "symbol": "VOO"}}}
DATA["docs/data/claudebot-dip-ledger.json"] = {"park": None}
assert "Live admission locked: research only; no new exposure" in chk(desk="park", side="buy", symbol="VOO", usd=60, buyingPower=65)["reasons"]
assert chk(desk="park", side="buy", symbol="TQQQ", usd=10, buyingPower=65)["allow"] is False
assert chk(desk="park", side="buy", symbol="VOO", usd=65, buyingPower=65)["allow"] is False      # must leave $1
assert chk(desk="park", side="sell", symbol="VOO", quantity="0.1")["allow"] is False              # nothing parked
DATA["docs/data/claudebot-dip-ledger.json"] = {"park": {"symbol": "VOO", "qty": 0.1}}
assert chk(desk="park", side="sell", symbol="VOO", quantity="0.1")["allow"]
for _k, _v in _saved.items():
    if _v is None: DATA.pop(_k, None)
    else: DATA[_k] = _v
# live spreads (board 2026-11-19)
DATA["claudebot/options_config.json"] = {"enabled": True, "boardApproval": {"approvalId": "x"}, "underlyings": ["SPY", "IWM"], "entry": {"widthUsd": 1}, "risk": {"maxLossPctOfAccount": 80, "noNewEntryDates": {"2026-11-04": "x"}}}
DATA["docs/data/claudebot-options-ledger.json"] = {"mode": "paper", "open": None}
assert chk(desk="spread", side="buy", symbol="SPY", usd=86, accountValue=500, buyingPower=110)["allow"] is False   # paper ledger
DATA["docs/data/claudebot-options-ledger.json"]["mode"] = "live"
assert chk(desk="spread", side="buy", symbol="SPY", usd=86, accountValue=500, buyingPower=110)["reasons"] == ["Live admission locked: research only; no new exposure"]
assert chk(desk="spread", side="buy", symbol="SPY", usd=86, accountValue=420, buyingPower=110)["allow"] is False    # $86 > the hard 20% of $420
assert chk(desk="spread", side="buy", symbol="SPY", usd=86, accountValue=500, buyingPower=50)["allow"] is False    # not enough cash
assert chk(desk="spread", side="buy", symbol="QQQ", usd=86, accountValue=500, buyingPower=110)["allow"] is False   # not on the list
assert chk(desk="spread", side="buy", symbol="SPY", usd=86, accountValue=500, buyingPower=110, now="2026-11-04T18:00:00Z")["allow"] is False   # event pause
DATA["docs/data/claudebot-options-ledger.json"]["open"] = {"underlying": "SPY"}
assert chk(desk="spread", side="buy", symbol="IWM", usd=86, accountValue=500, buyingPower=110)["allow"] is False   # one at a time
assert chk(desk="spread", side="sell", symbol="SPY", quantity="1")["allow"]
assert chk(desk="spread", side="sell", symbol="IWM", quantity="1")["allow"] is False
assert chk(desk="crypto", side="buy", symbol="BTC", usd=10)["allow"] is False   # no trend config in the test data: off
DATA["claudebot/config.json"] = {"enabled": True, "risk": {"maxPositionUsd": 15},
                                 "trend": {"enabled": True, "symbols": ["ETH"], "maxPositionUsd": 15, "boardApproval": {"approvalId": "x"}}}
DATA["docs/data/claudebot-ledger.json"] = {"open": None}
assert "Live admission locked: research only; no new exposure" in chk(desk="crypto", side="buy", symbol="ETH", usd=15)["reasons"]
assert chk(desk="crypto", side="buy", symbol="BTC", usd=10)["allow"] is False      # watched, not approved
assert chk(desk="crypto", side="buy", symbol="ETH", usd=16)["allow"] is False      # above the $15 cap
assert chk(desk="crypto", side="buy", symbol="ETH", usd=15, quoteAgeSec=999)["allow"] is False
DATA["claudebot/config.json"]["trend"]["maxPositionUsd"] = 500                      # a looser config cannot loosen the hard cap
assert chk(desk="crypto", side="buy", symbol="ETH", usd=100, buyingPower=500)["allow"] is False
DATA["docs/data/claudebot-ledger.json"] = {"open": {"symbol": "ETH"}}
assert chk(desk="crypto", side="buy", symbol="ETH", usd=15)["allow"] is False      # one at a time
assert chk(desk="crypto", side="sell", symbol="ETH", quantity="0.005")["allow"]
assert chk(desk="crypto", side="sell", symbol="BTC", quantity="0.001")["allow"] is False
DATA["claudebot/config.json"]["trend"]["enabled"] = False
DATA["docs/data/claudebot-dip-ledger.json"]["positions"].append({"symbol": "SPY", "usd": 25, "entryPrice": 600})
assert chk(desk="dip", side="buy", symbol="SPY", usd=25)["allow"] is False                # at max open (2)
# loss limits (board 2026-12-11 "Loss limits")
from datetime import datetime as _dt
_t = lambda s: _dt.fromisoformat(s.replace("Z", "+00:00"))
assert g.HARD["optbuy.maxPctOfAccount"] == 40 and g.HARD["optbuy.maxTotalPctOfAccount"] == 40 and g.HARD["spread.maxLossPctOfAccount"] == 20   # 2026-12-12 options back on (was 15 / 30)
DATA["claudebot/optbuy_config.json"]["risk"].update({"maxPremiumUsd": 1000, "maxPctOfAccount": 100, "maxTotalPctOfAccount": 100})
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=41, gatekeeper=GK, accountValue=100)["allow"] is False   # 41% of the account: over the 40% hard cap
assert chk(desk="optbuy", side="buy", symbol="SPY", usd=40, gatekeeper=GK, accountValue=100)["reasons"] == ["Live admission locked: research only; no new exposure"]
DATA["docs/data/claudebot-dip-ledger.json"]["positions"] = [{"symbol": "XLK", "usd": 25, "entryPrice": 174.68}]
s = g.update_state({}, 100.0, _t(NOW))
assert s["dayStartValue"] == 100 and s["peakValue"] == 100 and not s.get("brakeUntil")
s = g.update_state(s, 96.0, _t("2026-11-03T21:00:00Z"))                     # -4% today: still trading
assert not g.buy_brake(s, 96.0, _t("2026-11-03T21:00:00Z"))
DATA[g.STATE_FILE] = g.update_state(s, 94.9, _t(NOW))                       # -5.1% today: daily limit on
assert chk(desk="dip", side="buy", symbol="SPY", usd=20, accountValue=94.9)["allow"] is False
assert any("daily loss limit" in r for r in chk(desk="dip", side="buy", symbol="SPY", usd=20, accountValue=94.9)["reasons"])
assert chk(desk="dip", side="sell", symbol="XLK", quantity="0.143", accountValue=94.9)["allow"]   # exits never blocked
s2 = g.update_state(DATA[g.STATE_FILE], 94.9, _t("2026-11-04T15:00:00Z"))    # next day: new start value, buys allowed again
assert s2["dayStartValue"] == 94.9 and not g.buy_brake(s2, 94.9, _t("2026-11-04T15:00:00Z"))
s3 = g.update_state(s2, 84.0, _t("2026-11-05T15:00:00Z"))                   # 16% below the $100 high: 5-day brake
assert s3["brakeUntil"] == "2026-11-10" and g.buy_brake(s3, 84.0, _t("2026-11-06T15:00:00Z"))
s4 = g.update_state(s3, 85.0, _t("2026-11-10T15:00:00Z"))                   # brake over: high restarts at $85
assert not s4.get("brakeUntil") and s4["peakValue"] == 85 and not g.buy_brake(s4, 85.0, _t("2026-11-10T15:00:00Z"))
assert g.update_state(s4, float("nan"), _t(NOW)) == s4                      # bad value: state unchanged
DATA.pop(g.STATE_FILE)
print("governor tests passed")
