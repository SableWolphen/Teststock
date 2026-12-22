"""Scenario tests for the ClaudeBot planner. Run: python claudebot/test_bot.py"""
import importlib.util, os, copy
spec = importlib.util.spec_from_file_location("bot", os.path.join(os.path.dirname(__file__), "bot.py"))
bot = importlib.util.module_from_spec(spec); spec.loader.exec_module(bot)
_live = bot.load(bot.CONFIG)
cfg = {**_live, "enabled": True, "trend": {**(_live.get("trend") or {}), "enabled": False}}   # old hourly rule tested as if live
NOW = "2026-11-02T03:12:00Z"
SIG = {"generatedAt": "2026-11-02T03:05:00Z", "regime": {"riskOff": False}, "bestCandidate": "SOL",
       "coins": [{"symbol": "SOL", "lastClose": 180.0, "score": 2.1, "rsi": 61, "trend": "up", "atr": 1.5,
                  "exitSignal": False, "barTime": "2026-11-02T02:00:00Z", "blockers": []}]}
LED = {"equityIndex": 100, "open": None, "trades": [], "snapshots": [], "runs": []}
F = {"now": NOW, "accountValue": 17.26, "cryptoBuyingPower": 12.97, "positions": {"DOGE": 0.06},
     "openOrders": [], "quotes": {"SOL": {"bid": 180.1, "ask": 180.3}, "DOGE": {"bid": 0.17, "ask": 0.171}}}
def act(f=F, s=SIG, l=LED): return bot.plan(copy.deepcopy(f), cfg, copy.deepcopy(s), copy.deepcopy(l))["actions"]

a = act(); assert a[0]["do"] == "buy_market" and a[0]["dollarAmount"] == "12.32", a
assert act(f={**F, "cryptoBuyingPower": 112.97})[0]["dollarAmount"] == "15.00"
assert act(s={**SIG, "bestCandidate": None})[0]["do"] == "none"
assert act(s={**SIG, "generatedAt": "2026-11-01T20:00:00Z"})[0]["do"] == "none"
assert act(s={**SIG, "regime": {"riskOff": True}})[0]["do"] == "none"
assert act(f={**F, "accountValue": 9})[0]["do"] == "none"
assert "chasing" in act(f={**F, "quotes": {"SOL": {"bid": 184, "ask": 184.5}}})[0]["reason"]
assert "spread" in act(f={**F, "quotes": {"SOL": {"bid": 175, "ask": 180.3}}})[0]["reason"]

pos = {"symbol": "SOL", "enteredAt": "2026-11-02T01:00:00Z", "entryPrice": 180.0, "atr": 1.5,
       "stop": 177.0, "initialStop": 177.0, "target": 184.5, "allocationPct": 71}
L2 = {**LED, "open": pos}
F2 = {**F, "positions": {"SOL": 0.068}}
a = act(F2, SIG, L2); assert a == [{"do": "place_stop", "symbol": "SOL", "quantity": 0.068, "stopPrice": 177.0}], a
F3 = {**F2, "openOrders": [{"id": "o1", "symbol": "SOL", "side": "sell", "type": "stop_loss", "stopPrice": 177.0, "quantity": 0.068}]}
assert act(F3, SIG, L2)[0]["do"] == "none"
a = act({**F3, "quotes": {"SOL": {"bid": 182.4, "ask": 182.6}}}, SIG, L2)
assert [x["do"] for x in a] == ["cancel", "place_stop"] and a[1]["stopPrice"] == 181.71, a
a = act({**F3, "quotes": {"SOL": {"bid": 184.6, "ask": 184.8}}}, SIG, L2)
assert [x["do"] for x in a] == ["cancel", "sell_market"] and a[1]["reason"] == "target", a
a = act({**F3, "now": "2026-11-04T02:00:00Z"}, SIG, L2); assert a[-1]["do"] == "sell_market" and "time" in a[-1]["reason"]
sig_exit = {**SIG, "coins": [{**SIG["coins"][0], "exitSignal": True}]}
assert act(F3, sig_exit, L2)[-1]["reason"].startswith("trend break")
assert act({**F, "positions": {}}, SIG, L2)[0]["do"] == "record_stop_exit"
L3 = {**LED, "equityIndex": 90, "snapshots": [{"t": "2026-11-02T00:00:00Z", "index": 100}]}
assert "loss limit" in act(l=L3)[0]["reason"]
L4 = {**LED, "trades": [{"returnPct": -1.2, "exitedAt": "2026-11-02T02:30:00Z"}]}
assert "cooling" in act(l=L4)[0]["reason"]
print("all planner scenarios pass")


# ---------- daily trend rule (board 2026-12-05): ETH while above its 50-day average
TC = {**_live, "enabled": True}
assert TC["trend"]["enabled"] and TC["trend"]["symbols"] == ["ETH"]
DT_UP = {"day": "2026-12-08", "close": 3000.0, "avg": 2800.0, "above": True, "closeVsAvgPct": 7.14, "sma": 50}
DT_DN = {**DT_UP, "close": 2700.0, "above": False, "closeVsAvgPct": -3.6}
TS = {"generatedAt": "2026-12-09T15:00:00Z", "coins": [{"symbol": "ETH", "dailyTrend": DT_UP}, {"symbol": "BTC", "dailyTrend": DT_UP}]}
TF = {"now": "2026-12-09T15:20:00Z", "accountValue": 68.0, "cryptoBuyingPower": 26.0, "positions": {}, "openOrders": [],
      "quotes": {"ETH": {"bid": 3010.0, "ask": 3020.0}, "BTC": {"bid": 50000.0, "ask": 50050.0}}}
def tact(f=TF, s=TS, l=LED, c=TC): return bot.plan(copy.deepcopy(f), c, copy.deepcopy(s), copy.deepcopy(l))["actions"]
a = tact(); assert a[0]["do"] == "buy_market" and a[0]["symbol"] == "ETH" and a[0]["dollarAmount"] == "15.00" and a[0]["rule"] == "trend50", a
assert tact(f={**TF, "cryptoBuyingPower": 8.0})[0]["dollarAmount"] == "7.60"
assert tact(s={**TS, "coins": [{"symbol": "ETH", "dailyTrend": DT_DN}, {"symbol": "BTC", "dailyTrend": DT_UP}]})[0]["do"] == "none"   # BTC is watch-only
assert tact(s={**TS, "coins": [{"symbol": "ETH", "dailyTrend": None}]})[0]["do"] == "none"          # no data: no buy
assert tact(s={**TS, "generatedAt": "2026-12-09T10:00:00Z"})[0]["do"] == "none"                     # stale signal
assert "chasing" in tact(f={**TF, "quotes": {"ETH": {"bid": 3200.0, "ask": 3210.0}}})[0]["reason"]  # > 5% past the close
assert "spread" in tact(f={**TF, "quotes": {"ETH": {"bid": 2900.0, "ask": 3020.0}}})[0]["reason"]
assert tact(f={**TF, "positions": {"SOL": 1.0}, "quotes": {**TF["quotes"], "SOL": {"bid": 150, "ask": 151}}})[0]["do"] == "none"   # untracked coin
assert tact(c={**TC, "trend": {**TC["trend"], "enabled": False}})[0]["do"] == "none"   # desk off: no trend buys
# auto-rollback after 10 live trend trades with PF < 1.0
losers = [{"rule": "trend50", "returnPct": -2.0}] * 9 + [{"rule": "trend50", "returnPct": 3.0}]
assert "rolled back" in tact(l={**LED, "trades": losers})[0]["reason"]
assert tact(l={**LED, "trades": losers[:9]})[0]["do"] == "buy_market"
# holding: resting stop 20% under entry, sell when the daily close is below the average
TP = {"symbol": "ETH", "rule": "trend50", "enteredAt": "2026-12-09T15:21:00Z", "entryPrice": 3020.0, "atr": 0.0,
      "stop": 2416.0, "initialStop": 2416.0, "target": None, "allocationPct": 22}
TL = {**LED, "open": TP}
TF2 = {**TF, "positions": {"ETH": 0.00496}}
assert tact(TF2, TS, TL) == [{"do": "place_stop", "symbol": "ETH", "quantity": 0.00496, "stopPrice": 2416.0}]
TF3 = {**TF2, "openOrders": [{"id": "s1", "symbol": "ETH", "side": "sell", "type": "stop_loss", "stopPrice": 2416.0, "quantity": 0.00496}]}
assert tact(TF3, TS, TL)[0]["do"] == "none"
old_dn = {"symbol": "ETH", "dailyTrend": {**DT_DN, "day": "2026-12-08"}}            # the close that existed before we bought
assert tact(TF3, {**TS, "coins": [old_dn]}, TL)[0]["do"] == "none"
new_dn = {"symbol": "ETH", "dailyTrend": {**DT_DN, "day": "2026-12-10"}}
a = tact({**TF3, "now": "2026-12-11T15:00:00Z"}, {**TS, "generatedAt": "2026-12-11T14:30:00Z", "coins": [new_dn]}, TL)
assert a[0] == {"do": "cancel", "orderId": "s1", "why": "free coins for exit"} and a[1]["do"] == "sell_market", a
assert tact({**TF3, "quotes": {"ETH": {"bid": 2400.0, "ask": 2410.0}}}, TS, TL)[-1]["do"] == "sell_market"   # through the stop
assert tact({**TF3, "positions": {}, "openOrders": []}, TS, TL)[0]["do"] == "record_stop_exit"           # stop filled at the broker
# a trend position is still managed by the trend rules even if the desk is later switched off
assert tact(TF3, TS, TL, {**TC, "trend": {**TC["trend"], "enabled": False}})[0]["do"] == "none"
print("trend planner scenarios pass")
