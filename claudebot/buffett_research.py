#!/usr/bin/env python3
"""Buffett-style stock screen: HISTORY test (research only; board request 2026-12-05).

What drove Buffett's picks, turned into rules fixed BEFORE looking at results:
  Berkshire's published acquisition criteria (annual reports): demonstrated consistent earning power,
  good returns on equity with little or no debt, simple businesses, a sensible price; and
  "Buffett's Alpha" (Frazzini, Kabiller & Pedersen, FAJ 2018): his edge is explained by owning cheap,
  safe (low-beta), high-quality stocks, plus about 1.6x leverage (not copied here: leverage is banned live).

Rules, checked once a year at the end of June using only financial facts whose period ended by March 31
(so the annual report was public), plus prices up to that day:
  size        market value >= $2B (established businesses)
  earnings    net income positive in each of the last 5 years, and higher than 5 years earlier
  ROE         average return on equity >= 15% over the last 3 years, equity positive every year
  debt        long-term debt <= 3 years of net income (if no debt tag: total liabilities <= equity)
  price       earnings yield (EPS / price); EPS-based and share-count-based values must agree (catches splits)
  'simple business' and 'management' are judgment calls and are NOT coded.
Portfolios (equal weight, held a year, 0.05% cost per side, total return with dividends):
  buffett10    the 10 cheapest stocks that pass every rule
  buffett_safe the 10 passers with the best combined rank of cheapness and low beta (Buffett's Alpha)
  buffett_all  every passer
  benchmarks   SPY, and every $2B+ stock with data equal-weighted (same data, same survivorship bias)
Data: SEC XBRL "frames" (all filers per concept per year) and Alpaca monthly bars. Limitation: tickers
come from today's SEC list, so companies that disappeared are missing (survivorship bias); the
equal-weight benchmark carries the same bias, so compare against it, not just SPY.
Writes docs/data/claudebot-buffett-research.json (incl. currentPicks for the paper desk). No orders.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "data", "claudebot-buffett-research.json")
SEC_UA = os.environ.get("SEC_USER_AGENT") or "Teststock ClaudeBot research teststock-research@users.noreply.github.com"
FIRST_YEAR = 2017
MIN_CAP = 2e9
COST = 0.0005
N = 10
SPLIT_YEAR = 2022
MIN_UNIVERSE = 300  # fewer $2B+ stocks with prices than this = the price history does not reach back that far
FEED = None


def get(url, headers, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 * (i + 1))
        except Exception:  # noqa: BLE001
            time.sleep(2 * (i + 1))
    return None


# ------------------------------------------------------------------ SEC fundamentals
def frame(concept, unit, period):
    d = get(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/{unit}/{period}.json", {"User-Agent": SEC_UA})
    time.sleep(0.15)
    return {int(x["cik"]): (float(x["val"]), x["end"]) for x in (d or {}).get("data", [])}


def load_fundamentals(years):
    f = {}
    for y in years:
        f[y] = {
            "ni": frame("NetIncomeLoss", "USD", f"CY{y}"),
            "eps": frame("EarningsPerShareDiluted", "USD-per-shares", f"CY{y}"),
            "sh": frame("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", f"CY{y}"),
            "eq": frame("StockholdersEquity", "USD", f"CY{y}Q4I"),
            "ltd": frame("LongTermDebtNoncurrent", "USD", f"CY{y}Q4I"),
            "ltd2": frame("LongTermDebt", "USD", f"CY{y}Q4I"),
            "liab": frame("Liabilities", "USD", f"CY{y}Q4I"),
        }
        print(y, {k: len(v) for k, v in f[y].items()})
    return f


def fact(f, y, key, cik, cutoff):
    v = f.get(y, {}).get(key, {}).get(cik)
    return v[0] if v and v[1] <= cutoff else None


def tickers():
    d = get("https://www.sec.gov/files/company_tickers.json", {"User-Agent": SEC_UA})
    out = {}
    for x in (d or {}).values():
        out.setdefault(int(x["cik_str"]), x["ticker"].upper().replace("-", "."))
    return out


# ------------------------------------------------------------------ prices
def monthly(symbols, adjustment):
    """{symbol: {'YYYY-MM': close}} from Alpaca monthly bars."""
    h = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    out = {}
    syms = sorted(set(symbols))
    global FEED
    if FEED is None:  # SIP has the longer history; fall back to IEX if the data plan refuses it
        probe = get(f"https://data.alpaca.markets/v2/stocks/bars?symbols=SPY&timeframe=1Month&start={FIRST_YEAR - 4}-01-01&feed=sip&end=2024-01-01", h, tries=2)
        FEED = "sip" if probe and (probe.get("bars") or {}).get("SPY") else "iex"
        print("price feed:", FEED)
    for i in range(0, len(syms), 100):
        tok = None
        while True:
            q = (f"symbols={','.join(syms[i:i + 100])}&timeframe=1Month&start={FIRST_YEAR - 4}-01-01&adjustment={adjustment}"
                 f"&feed={FEED}&limit=10000" + (f"&page_token={tok}" if tok else ""))
            d = get(f"https://data.alpaca.markets/v2/stocks/bars?{q}", h) or {}
            for s, bars in (d.get("bars") or {}).items():
                for b in bars:
                    out.setdefault(s, {})[b["t"][:7]] = float(b["c"])
            tok = d.get("next_page_token")
            if not tok:
                break
    return out


def months_between(a, b):
    ys, ms = int(a[:4]), int(a[5:])
    out = []
    while f"{ys:04d}-{ms:02d}" <= b:
        out.append(f"{ys:04d}-{ms:02d}")
        ms += 1
        if ms == 13:
            ys, ms = ys + 1, 1
    return out


def beta(px, spy, end_month, n=36):
    ms = [m for m in months_between(f"{int(end_month[:4]) - 4}-01", end_month) if m in px and m in spy][-(n + 1):]
    if len(ms) < 13:
        return None
    r = [px[ms[i]] / px[ms[i - 1]] - 1 for i in range(1, len(ms))]
    m = [spy[ms[i]] / spy[ms[i - 1]] - 1 for i in range(1, len(ms))]
    mm, rm = sum(m) / len(m), sum(r) / len(r)
    var = sum((x - mm) ** 2 for x in m)
    return sum((a - rm) * (b - mm) for a, b in zip(r, m)) / var if var else None


# ------------------------------------------------------------------ screen
def screen(f, tick, raw, adj, spy_adj, year):
    """Candidates at the end of June `year`, using facts whose period ended by March 31 of `year`."""
    cutoff, month = f"{year}-03-31", f"{year}-06"
    y1 = year - 1
    universe, passers = [], []
    for cik, sym in tick.items():
        price = raw.get(sym, {}).get(month)
        if not price or sym not in adj:
            continue
        ni = [fact(f, y1 - k, "ni", cik, cutoff) for k in range(5)]
        sh = fact(f, y1, "sh", cik, cutoff)
        if ni[0] is None or not sh:
            continue
        cap = price * sh
        if cap < MIN_CAP:
            continue
        universe.append(sym)
        eps = fact(f, y1, "eps", cik, cutoff)
        if any(x is None or x <= 0 for x in ni) or ni[0] <= ni[4]:
            continue
        eqs = [fact(f, y1 - k, "eq", cik, cutoff) for k in range(3)]
        if any(e is None or e <= 0 for e in eqs):
            continue
        roe = sum(ni[k] / eqs[k] for k in range(3)) / 3
        if roe < 0.15:
            continue
        ltd = fact(f, y1, "ltd", cik, cutoff)
        ltd = ltd if ltd is not None else fact(f, y1, "ltd2", cik, cutoff)
        if ltd is not None:
            if ltd > 3 * ni[0]:
                continue
        else:
            liab = fact(f, y1, "liab", cik, cutoff)
            if liab is None or liab > eqs[0]:
                continue
        ey_cap = ni[0] / cap
        if eps:
            ey_eps = eps / price
            if ey_eps <= 0 or abs(ey_eps / ey_cap - 1) > 0.3:
                continue  # share counts and EPS disagree (split / share-class issue): skip, never guess
        passers.append({"symbol": sym, "cik": cik, "earningsYieldPct": round(100 * ey_cap, 2), "roePct": round(100 * roe, 1),
                        "marketCapB": round(cap / 1e9, 1), "beta": None if not spy_adj else
                        (round(b, 2) if (b := beta(adj[sym], spy_adj, month)) is not None else None)})
    return universe, passers


def pick(passers):
    cheap = sorted(passers, key=lambda x: -x["earningsYieldPct"])
    b10 = [x["symbol"] for x in cheap[:N]]
    withb = [x for x in passers if x["beta"] is not None]
    r_ey = {x["symbol"]: i for i, x in enumerate(sorted(withb, key=lambda x: -x["earningsYieldPct"]))}
    r_b = {x["symbol"]: i for i, x in enumerate(sorted(withb, key=lambda x: x["beta"]))}
    safe = sorted(withb, key=lambda x: r_ey[x["symbol"]] + r_b[x["symbol"]])
    return {"buffett10": b10, "buffett_safe": [x["symbol"] for x in safe[:N]], "buffett_all": [x["symbol"] for x in passers]}


def hold(adj, syms, start, end):
    """Equal-weight buy-and-hold from `start` month close to each month through `end`. Returns [(month, value)]."""
    syms = [s for s in syms if start in adj.get(s, {})]
    if not syms:
        return []
    out = []
    for m in months_between(start, end)[1:]:
        vals = []
        for s in syms:
            p = adj[s]
            last = max((k for k in p if start <= k <= m), default=start)  # a delisted stock keeps its last price
            vals.append(p[last] / p[start])
        out.append((m, sum(vals) / len(vals)))
    return out


def summarize(curve, years):
    """curve: [(month, cumulative value)] starting from 1.0 before the first month."""
    if not curve:
        return None
    v = [1.0] + [x[1] for x in curve]
    peak, dd = 1.0, 0.0
    for x in v:
        peak = max(peak, x)
        dd = max(dd, 1 - x / peak)
    rets = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    mean = sum(rets) / len(rets)
    sd = (sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)) ** 0.5
    return {"totalPct": round(100 * (v[-1] - 1), 1), "perYearPct": round(100 * (v[-1] ** (1 / years) - 1), 1) if years > 0 else None,
            "maxDrawdownPct": round(100 * dd, 1), "sharpe": round(mean / sd * 12 ** 0.5, 2) if sd else None}


def main():
    now = datetime.now(timezone.utc)
    last_year = now.year if now.month >= 7 else now.year - 1
    years = list(range(FIRST_YEAR - 6, last_year))
    f = load_fundamentals(years)
    tick = tickers()
    syms = [s for c, s in tick.items() if any(c in f[y]["ni"] for y in years[-8:])]
    print("symbols with SEC net income facts:", len(syms))
    raw, adj = monthly(syms + ["SPY"], "raw"), monthly(syms + ["SPY"], "all")
    spy = adj.get("SPY", {})
    end_month = max(spy) if spy else now.strftime("%Y-%m")
    curves = {k: [] for k in ("buffett10", "buffett_safe", "buffett_all", "equalweight", "spy")}
    yearly, current, skipped, first_valid = [], None, [], None
    for y in range(FIRST_YEAR, last_year + 1):
        universe, passers = screen(f, tick, raw, adj, spy, y)
        if len(universe) < MIN_UNIVERSE:
            skipped.append({"year": y, "universe": len(universe)})
            print(y, "skipped: price history too thin", len(universe))
            continue
        first_valid = first_valid or y
        picks = pick(passers)
        start = f"{y}-06"
        end = min(f"{y + 1}-06", end_month)
        row = {"year": f"{y}-06 to {end}", "universe": len(universe), "passers": len(passers), "picks": {k: picks[k] for k in ("buffett10", "buffett_safe")}, "returnsPct": {}}
        groups = {**picks, "equalweight": universe, "spy": ["SPY"]}
        for k, members in groups.items():
            c = hold(adj, members, start, end)
            if not c:
                continue
            gross = c[-1][1]
            net = gross * (1 - COST) ** 2 if k != "spy" else gross
            row["returnsPct"][k] = round(100 * (net - 1), 1)
            base = curves[k][-1][1] if curves[k] else 1.0
            curves[k] += [(m, base * v * ((1 - COST) ** 2 if k != "spy" else 1)) for m, v in c]
        yearly.append(row)
        current = {"asOf": start, "nextRebalance": f"{y + 1}-06-30", "picks": picks, "passers": sorted(passers, key=lambda x: -x["earningsYieldPct"])}
        print(row["year"], row["passers"], row["returnsPct"])

    def period(lo, hi):
        res = {}
        for k, c in curves.items():
            seg = [(m, v) for m, v in c if lo < m <= hi]
            if not seg:
                continue
            base = next((v for m, v in c if m == lo), 1.0)
            res[k] = summarize([(m, v / base) for m, v in seg], len(seg) / 12)
        return res

    first_valid = first_valid or last_year
    split_year = first_valid + max(1, (last_year + 1 - first_valid) // 2)
    first = f"{first_valid}-06"
    split = f"{split_year}-06"
    out = {
        "schemaVersion": 1,
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "note": ("RESEARCH ONLY. Buffett-style rules (Berkshire's acquisition criteria + 'Buffett's Alpha': cheap, safe, quality) replayed "
                 "once a year since 2017 on SEC filings and Alpaca prices. Survivorship bias: today's ticker list only. Past results do not "
                 "predict future results. No orders, no live rule changes."),
        "rules": ["market value >= $2B", "net income positive 5 years running and higher than 5 years ago",
                  "average ROE >= 15% over 3 years with positive equity", "long-term debt <= 3x net income (else liabilities <= equity)",
                  "rank by earnings yield (cheap); buffett_safe also ranks by low 36-month beta",
                  "not coded: simple business, management quality, leverage (~1.6x for Berkshire, banned here)"],
        "sources": ["https://www.berkshirehathaway.com/2001ar/acq.html", "https://www.nber.org/papers/w19681"],
        "dataSource": {"fundamentals": "SEC XBRL frames API (facts with period end <= March 31 of the rebalance year)",
                       "prices": f"Alpaca monthly bars, {FEED} feed; 'raw' for valuation, 'all' (splits + dividends) for returns",
                       "tickers": "SEC company_tickers.json (current companies only)", "lastMonth": end_month},
        "costPerSidePct": 100 * COST,
        "periods": {"all": period(first, end_month), "older": period(first, split), "newer": period(split, end_month)},
        "periodSplit": {"older": f"{first} to {split}", "newer": f"{split} to {end_month}"},
        "skippedYears": skipped,
        "yearly": yearly,
        "currentPicks": current,
    }
    p = out["periods"]
    def beats(k, a, b):
        try:
            return p[k][a]["perYearPct"] > p[k][b]["perYearPct"]
        except (KeyError, TypeError):
            return False
    out["verdict"] = {v: all(beats(k, v, "spy") and beats(k, v, "equalweight") for k in ("older", "newer"))
                      for v in ("buffett10", "buffett_safe", "buffett_all")}
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps(out["periods"], indent=1))
    print("beats SPY and equal-weight in both periods:", out["verdict"])


if __name__ == "__main__":
    main()
