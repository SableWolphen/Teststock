"""LEAPS + cash-secured put paper desk. Run: python claudebot/test_leaps_csp_paper.py"""
import copy, json, os, re, sys
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import leaps_csp_paper as m

cfg = json.load(open(m.CONFIG)); C = cfg["strategies"]; C["leaps"]["symbols"] = C["csp"]["symbols"] = ["XLF"]
assert cfg["mode"] == "paper"
NOW = datetime(2026, 12, 22, 17, 0, tzinfo=timezone.utc); TODAY = date(2026, 12, 22)   # 11:00 CT
S = 55.0; UP = [45 + i * 0.045 for i in range(210)]
sn = lambda b, a, d=None: {"latestQuote": {"bp": b, "ap": a}, **({"greeks": {"delta": d}} if d is not None else {})}
def occ(exp, k, kind): return f"XLF{exp:%y%m%d}{kind}{int(round(k * 1000)):08d}"
def build(kind, days, ks, gap=0.04, greeks=True):
    out = {}
    for n in days:
        exp = TODAY + timedelta(days=n)
        for k in ks:
            p, d = m.bs(S, k, n / 365, 0.2, kind)
            out[occ(exp, k, kind)] = sn(round(max(p - gap / 2, 0.01), 2), round(p + gap / 2, 2), d if greeks else None)
    return out
def chain(und, kind, lo, hi, a, b, **k):
    return build(kind, (395, 542, 724) if kind == "C" else (31, 38), range(40, 56), **k)
none = lambda ids: {}
def fresh(): return m.new_ledger(cfg)

led = fresh(); m.step(led, cfg, NOW, {"XLF": (S, UP)}, none, chain)
L, P = led["strategies"]["leaps"]["open"]["XLF"], led["strategies"]["csp"]["open"]["XLF"]
assert L["expiration"] == (TODAY + timedelta(days=542)).isoformat() and 0.65 <= L["delta"] <= 0.85, L
assert -0.25 <= P["delta"] < 0 and P["strike"] < S, P
assert abs(L["cashUsd"] - (L["price"] * 100 + 0.05)) < 0.01 and abs(P["cashUsd"] - ((P["strike"] - P["price"]) * 100 + 0.05)) < 0.01   # real cash tied up
assert L["openPnlUsd"] < 0 and P["openPnlUsd"] < 0                                   # the buy/sell gap is a cost from the start
row = {r["id"]: r for r in led["leaderboard"]}
assert row["csp"]["minCashPerTradeUsd"] > 4000 and not row["csp"]["paperProven"]
# a feed without greeks picks the same contracts
g = fresh(); m.step(g, cfg, NOW, {"XLF": (S, UP)}, none, lambda *a: chain(*a, greeks=False))
assert g["strategies"]["leaps"]["open"]["XLF"]["symbol"] == L["symbol"] and g["strategies"]["csp"]["open"]["XLF"]["symbol"] == P["symbol"]
# one look a day; filters
b4 = copy.deepcopy(led["strategies"]); m.step(led, cfg, NOW + timedelta(minutes=5), {}, none, chain); assert led["strategies"] == b4
def tried(stock, ch=chain, now=NOW):
    x = fresh(); ev = m.step(x, cfg, now, stock, none, ch); return x, ev
x, ev = tried({"XLF": (40, UP)}); assert not x["strategies"]["leaps"]["open"] and any("200-day" in e for e in ev)
x, ev = tried({"XLF": (S, UP)}, lambda *a: chain(*a, gap=2.0)); assert not x["strategies"]["leaps"]["open"] and any("too wide" in e for e in ev), ev
x, _ = tried({"XLF": (S, UP)}, now=NOW.replace(hour=21)); assert not x["strategies"]["csp"]["open"] and not x["checked"]
def boom(*a): raise OSError("down")
x, ev = tried({"XLF": (S, UP)}, boom); assert not x["checked"] and any("quotes failed" in e for e in ev)     # retried next pass
# exits
def later(days, lq, pq, base=led):
    y = copy.deepcopy(base); y["checked"] = {k: "2099-01-01" for k in C}
    t = NOW + timedelta(days=days); y["checked"] = {k: t.date().isoformat() for k in C}
    m.step(y, cfg, t, {}, lambda ids: {L["symbol"]: lq, P["symbol"]: pq}, chain); return y["strategies"]
c, k = L["price"], P["price"]; hold_l, hold_p = sn(c, c + .04), sn(k - .04, k)
s = later(3, hold_l, hold_p); assert s["leaps"]["open"] and s["csp"]["open"]
s = later(3, sn(c * 1.5 + .01, c * 1.5 + .05), sn(.01, round(k * .5, 2) - .01))
assert s["leaps"]["trades"][0]["why"] == s["csp"]["trades"][0]["why"] == "profit target" and s["leaps"]["trades"][0]["pnlUsd"] > 0 < s["csp"]["trades"][0]["pnlUsd"]
s = later(3, sn(c * .64, c * .66), sn(k * 3, k * 3.1)); assert s["leaps"]["trades"][0]["why"] == s["csp"]["trades"][0]["why"] == "stop"
assert s["csp"]["trades"][0]["pnlUsd"] < 0 > s["leaps"]["trades"][0]["pnlUsd"]
s = later(370, hold_l, hold_p); assert s["leaps"]["trades"][0]["why"] == "too little time left" and s["csp"]["trades"][0]["why"] == "expiry near"
s = later(3, sn(0, 0), {}); assert s["leaps"]["open"] and s["csp"]["open"]              # no quote is never a sale
s = later(0, sn(c * 2, c * 2.01), hold_p); assert s["leaps"]["open"]                    # no same-day round trip
# readiness needs trades AND profit, and there is no order code in the file
r = cfg["readiness"]; t = lambda p: {"pnlUsd": p, "cashUsd": 1}
assert not m.row("csp", {"name": "", "open": {}, "trades": [t(5)] * 19}, r)["paperProven"]
assert m.row("csp", {"name": "", "open": {}, "trades": [t(5)] * 15 + [t(-5)] * 5}, r)["paperProven"]
assert not m.row("csp", {"name": "", "open": {}, "trades": [t(5)] * 10 + [t(-5)] * 10}, r)["paperProven"]
src = open(m.__file__).read(); assert "/v2/orders" not in src and "paper-api" not in src
print("leaps + csp paper desk ok")
