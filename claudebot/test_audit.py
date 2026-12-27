"""The bosses must catch loosened rules and broken books. Run: python claudebot/test_audit.py"""
import importlib.util, os, json, copy
spec = importlib.util.spec_from_file_location("au", os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit.py"))
au = importlib.util.module_from_spec(spec); spec.loader.exec_module(au)
orig_load, orig_out = au.load, au.OUT
au.OUT = os.devnull
def with_patch(fn):
    def load(path, default=None):
        d = orig_load(path, default); return fn(str(path).replace("\\", "/"), copy.deepcopy(d))
    au.load = load
    try: return au.run()
    finally: au.load = orig_load
def status(o, mgr): return next(r for r in o["reports"] if r["manager"] == mgr)["status"]
o = with_patch(lambda p, d: ({**d, "risk": {**d["risk"], "maxPositionUsd": 500}} if p.endswith("claudebot/config.json") else d))
assert status(o, "guard") == "fail" and o["ceo"]["status"] == "fail", o["reports"][0]
o = with_patch(lambda p, d: ({**d, "entry": {**d["entry"], "widthUsd": 5}} if p.endswith("options_config.json") else d))
assert status(o, "guard") == "fail"
o = with_patch(lambda p, d: ({**d, "trades": [{"credit": .2, "debit": .1, "pnlUsd": 50, "label": "x", "enteredAt": "2026-11-04T16:00:00Z"}]} if p.endswith("claudebot-options-ledger.json") else d))
assert status(o, "atlas") == "fail"
o = with_patch(lambda p, d: ({**d, "account_number": "123"} if p.endswith("claudebot-ledger.json") else d))
assert status(o, "atlas") == "fail"
# A retired agent's archived output must never count as fresh work or a pass.
o = with_patch(lambda p, d: (
    {"fired": [{"agent": "sim"}, {"agent": "echo"}]}
    if p.endswith("claudebot-hr.json") else d))
checks = next(r for r in o["reports"] if r["manager"] == "analyst")["checks"]
assert next(x for x in checks if x["agent"] == "sim")["status"] == "inactive"
assert next(x for x in checks if x["agent"] == "echo")["status"] == "inactive"
assert all(x["status"] != "pass" for x in checks if x["agent"] in ("sim", "echo"))
assert "vega" in {x["agent"] for x in checks}
assert "clio" in {x["agent"] for x in checks}
assert "moxie" in {x["agent"] for x in checks}
assert "scout" in {x["agent"] for x in checks}
assert next(x for x in checks if x["agent"] == "scout")["check"] == "ETF Dip watch covers approved symbols"
# Scout should fail for missing ETF watch even if the crypto feed is fresh.
o = with_patch(lambda p, d: (
    {**d, "dipWatch": []}
    if p.endswith("claudebot-optbuy-scan.json") else d))
checks = next(r for r in o["reports"] if r["manager"] == "analyst")["checks"]
assert any(x["agent"] == "scout" and x["status"] == "fail" for x in checks), checks
# New live ETF strategies must have separately recorded approval, not just paper wins.
o = with_patch(lambda p, d: (
    {**d, "edges": {"double7": {"enabled": True, "promotion": {"paperTrades": 99}}}}
    if p.endswith("claudebot/dip_config.json") else d))
checks = next(r for r in o["reports"] if r["manager"] == "guard")["checks"]
assert any(x["check"] == "Live edge requires separate recorded board approval" and x["status"] == "fail" for x in checks)
# Market-wide cheap-stock option (board 2026-11-11 'watch all stocks'): passes only when bought by that rule,
# found by the nightly scan, and priced within the rule's ceiling. Anything else still fails.
# these scenarios test the cheap-stock rule while it is ON (the live desk was switched off 2026-11-19)
ON = lambda d: {**d, "enabled": True, "rules": {**(d.get("rules") or {}), "cheapStock": {**((d.get("rules") or {}).get("cheapStock") or {}), "enabled": True}}}
def bought(pos):
    o = with_patch(lambda p, d: ({**d, "positions": [pos], "open": None} if p.endswith("claudebot-optbuy-ledger.json") else
                                 {**d, "discovered": ["ZZZQ"], "symbols": {**(d.get("symbols") or {}), "ZZZQ": {}}} if p.endswith("claudebot-optbuy-scan.json") else
                                 ON(d) if p.endswith("claudebot/optbuy_config.json") else d))
    return next(x for r in o["reports"] for x in r["checks"] if x["check"] == "Bought options within limits")["status"]
ok = {"symbol": "ZZZQ", "label": "ZZZQ 12-18 10C", "rule": "cheapStock", "underlyingPx": 9.8, "entryPrice": 0.20, "enteredAt": "2026-11-11T19:00:00Z"}   # within the $25 cap (board 2026-11-20)
assert bought(ok) == "pass"
assert bought({**ok, "symbol": "NOTSCANNED"}) == "fail"          # not found by the scan
assert bought({**ok, "rule": "index"}) == "fail"                  # another rule cannot use the market-wide list
assert bought({**ok, "rule": None}) == "fail"
assert bought({**ok, "underlyingPx": 40}) == "fail"              # above the cheap-stock price ceiling
assert bought({**ok, "underlyingPx": None}) == "fail"
o = with_patch(lambda p, d: ({**d, "positions": [ok], "open": None} if p.endswith("claudebot-optbuy-ledger.json") else
                             {**d, "discovered": ["ZZZQ"]} if p.endswith("claudebot-optbuy-scan.json") else
                             {**d, "rules": {**d["rules"], "cheapStock": {**d["rules"]["cheapStock"], "enabled": False}}} if p.endswith("optbuy_config.json") else d))
assert next(x for r in o["reports"] for x in r["checks"] if x["check"] == "Bought options within limits")["status"] == "fail"   # rule switched off
print("all audit scenarios pass")
# Crypto daily trend rule (board 2026-12-05): the audit fails anything looser than the board approved.
def crypto_guard(cfg_fn=None, led_fn=None):
    o = with_patch(lambda p, d: (cfg_fn(d) if cfg_fn and p.endswith("claudebot/config.json") else
                                 led_fn(d) if led_fn and p.endswith("claudebot-ledger.json") else d))
    return {x["check"]: x["status"] for r in o["reports"] for x in r["checks"] if x["agent"] == "crypto"}
TR = lambda d, **kw: {**d, "trend": {**(d.get("trend") or {}), "enabled": True, **kw}}
c = crypto_guard(lambda d: TR(d))
assert c["Crypto trend rule within board limits"] == "pass", c
assert crypto_guard(lambda d: TR(d, maxPositionUsd=25))["Crypto trend rule within board limits"] == "fail"        # bigger size
assert crypto_guard(lambda d: TR(d, stopPct=30))["Crypto trend rule within board limits"] == "fail"               # looser stop
assert crypto_guard(lambda d: TR(d, symbols=["ETH", "SOL"]))["Crypto trend rule within board limits"] == "fail"   # new coin
assert crypto_guard(lambda d: TR(d, symbols=["BTC"]))["Crypto trend rule within board limits"] == "fail"          # watched only
assert crypto_guard(lambda d: TR(d, rollback={"afterTrades": 20, "minProfitFactor": 1.0}))["Crypto trend rule within board limits"] == "fail"
assert crypto_guard(lambda d: TR(d, rollback={"afterTrades": 10, "minProfitFactor": 0.8}))["Crypto trend rule within board limits"] == "fail"
assert crypto_guard(lambda d: TR(d, boardApproval={}))["Crypto trend rule within board limits"] == "fail"
assert crypto_guard(lambda d: TR(d, stopPct=15))["Crypto trend rule within board limits"] == "pass"               # tighter is fine
pos = {"symbol": "ETH", "rule": "trend50", "enteredAt": "2026-12-07T01:00:00Z", "entryPrice": 4000.0, "stop": 3200.0}
OPEN = lambda p: (lambda d: {**d, "open": p})
assert crypto_guard(led_fn=OPEN(pos))["Open trend position: approved coin, stop not loosened"] == "pass"
assert crypto_guard(led_fn=OPEN({**pos, "stop": 3000.0}))["Open trend position: approved coin, stop not loosened"] == "fail"   # 25% under
assert crypto_guard(led_fn=OPEN({**pos, "symbol": "DOGE"}))["Open trend position: approved coin, stop not loosened"] == "fail"
assert crypto_guard(led_fn=OPEN({**pos, "stop": None}))["Open trend position: approved coin, stop not loosened"] == "fail"
def tr(i, ret): return {"rule": "trend50", "returnPct": ret, "enteredAt": f"2027-01-{i + 1:02d}T00:00:00Z", "exitedAt": f"2027-01-{i + 1:02d}T12:00:00Z"}
losing = [tr(i, 1.0 if i < 3 else -1.0) for i in range(10)]                     # PF 3/7 < 1 after 10 trades
RB = "Trend rule auto-rollback respected"
assert crypto_guard(led_fn=lambda d: {**d, "trades": losing, "open": None})[RB] == "pass"
assert crypto_guard(led_fn=lambda d: {**d, "trades": losing + [tr(20, 2.0)], "open": None})[RB] == "fail"           # bought after rollback
assert crypto_guard(led_fn=lambda d: {**d, "trades": losing, "open": {**pos, "enteredAt": "2027-02-01T00:00:00Z"}})[RB] == "fail"
winning = [tr(i, 2.0 if i < 6 else -1.0) for i in range(10)]                    # PF 12/4: keeps trading
assert crypto_guard(led_fn=lambda d: {**d, "trades": winning + [tr(20, 1.0)], "open": None})[RB] == "pass"
print("audit tests ok")
# CEO 2026-12-13: a live edge rule past its auto-rollback point (10+ live trades, PF < 1.0) may not buy again.
def edge_guard(trades, positions=None, enabled=True):
    o = with_patch(lambda p, d: ({**d, "trades": trades, "positions": positions or [], "open": None} if p.endswith("claudebot-dip-ledger.json") else
                                 {**d, "edges": {"double7": {**(d.get("edges") or {}).get("double7", {}), "enabled": enabled}}} if p.endswith("claudebot/dip_config.json") else d))
    cs = [x for r in o["reports"] for x in r["checks"]]
    return (next(x for x in cs if x["check"] == "Edge auto-rollback respected")["status"],
            next((x["status"] for x in cs if x["check"] == "Rolled-back edge switched off"), None))
def et(i, pnl, rule="double7"): return {"rule": rule, "symbol": "XLF", "pnlUsd": pnl, "usd": 17, "entryPrice": 100.0, "exitPrice": 100 * (1 + pnl / 17), "enteredAt": f"2027-01-{i + 1:02d}T15:00:00Z", "exitedAt": f"2027-01-{i + 1:02d}T19:00:00Z"}
loss10 = [et(i, -1) for i in range(10)]
assert edge_guard([et(i, -1) for i in range(9)]) == ("pass", None)                  # 9 trades: no rollback yet
assert edge_guard(loss10) == ("pass", "warn")                                       # crossed, still on: warn until edge_promote runs
assert edge_guard(loss10, enabled=False) == ("pass", None)                          # crossed and switched off
assert edge_guard(loss10 + [et(12, 5)], enabled=False)[0] == "fail"                 # a buy after the rollback
pos = {"symbol": "XLE", "rule": "double7", "usd": 17, "pctOfAccount": 25, "enteredAt": "2027-01-20T15:00:00Z"}
assert edge_guard(loss10, [pos], enabled=False)[0] == "fail"                        # an open position bought after it
assert edge_guard(loss10, [{**pos, "enteredAt": "2027-01-05T15:00:00Z"}], enabled=False)[0] == "pass"   # bought before: leaves by its sell rules
assert edge_guard([et(i, 1.5 if i % 2 else -1) for i in range(10)] + [et(12, 1)]) == ("pass", None)    # PF 1.5: stays live
assert edge_guard([et(i, -1, "down3") for i in range(10)] + [et(12, 1)])[0] == "pass"                  # other rule's losses do not count
print("edge rollback audit ok")

# CEO 2026-12-20: research feeds that go quiet while every run stays green are flagged (warn only)
from datetime import datetime as _dt, timezone as _tz
_u = lambda s: _dt.fromisoformat(s).replace(tzinfo=_tz.utc)
assert au.feed_current("2026-12-18", _u("2026-12-20T15:00"))[0]                 # weekend: Friday is the latest
assert au.feed_current("2026-12-18", _u("2026-12-21T12:00"))[0]                 # Monday pre-open: still Friday
assert au.feed_current("2026-12-18", _u("2026-12-21T22:00"))[0]                 # Monday after close: 1 behind, market shut
assert not au.feed_current("2026-12-17", _u("2026-12-21T15:00"))[0]             # Monday open on Thursday's list
assert not au.feed_current("2026-12-17", _u("2026-12-22T12:00"))[0]             # 2 sessions behind
assert not au.feed_current("", _u("2026-12-21T12:00"))[0]
assert au.feed_current("2026-12-24", _u("2026-12-28T12:00"))[0]                 # over Christmas
cs = [x for r in au.run()["reports"] for x in r["checks"]]
assert {"Market-wide lab has the latest session", "Fast-paper top list is current"} <= {x["check"] for x in cs}
assert all(x["status"] in ("pass", "warn") for x in cs if x["check"] in ("Market-wide lab has the latest session", "Fast-paper top list is current"))

# CEO 2026-12-27: full-speed paper test must have watched the newest finished session from the open
from datetime import datetime as _dt, timezone as _tz
_now = _dt(2026, 12, 29, 2, 0, tzinfo=_tz.utc)                 # evening of Mon 12-28 (CT)
assert au.fast_paper_on_time({"sessions": {"2026-12-28": "no signal from the top list"}}, _now)[0]
assert not au.fast_paper_on_time({"sessions": {"2026-12-28": "no signal from the top list (watched only from 14:56 ET: the run started late)"}}, _now)[0]
assert not au.fast_paper_on_time({"sessions": {"2026-12-23": "no signal from the top list"}}, _now)[0]
assert not au.fast_paper_on_time({}, _now)[0]
assert "Fast-paper test watched the latest session from the open" in {x["check"] for x in cs}
print("feed freshness audit ok")
