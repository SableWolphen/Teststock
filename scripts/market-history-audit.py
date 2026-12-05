#!/usr/bin/env python3
"""Reproduce the historical U.S. market benchmark; no network or broker access."""
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile


def load_months(path):
    with ZipFile(path) as archive:
        files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(files) != 1:
            raise ValueError("Expected exactly one Fama/French CSV")
        raw = archive.read(files[0]).decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(raw)))
    if ["", "Mkt-RF", "SMB", "HML", "RF"] not in [[x.strip() for x in row] for row in parsed]:
        raise ValueError("Unexpected factor columns")
    rows = [(r[0], (float(r[1]) + float(r[4])) / 100, float(r[4]) / 100)
            for r in parsed if len(r) == 5 and re.fullmatch(r"\d{6}", r[0])]
    if len(rows) < 24 or rows[0][0] != "192607":
        raise ValueError("Incomplete factor history")
    indices = []
    for date, market, bills in rows:
        year, month = int(date[:4]), int(date[4:])
        if not 1 <= month <= 12 or not all(math.isfinite(x) and -1 < x < 1 for x in (market, bills)):
            raise ValueError("Invalid date or monthly observation")
        indices.append(year * 12 + month)
    if any(b - a != 1 for a, b in zip(indices, indices[1:])):
        raise ValueError("Dates not consecutive")
    return rows


def stats(returns):
    equity = peak = 1.0
    worst = 0.0
    for r in returns:
        equity *= 1 + r
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    rolling = [math.prod(1 + r for r in returns[i:i + 12]) - 1 for i in range(len(returns) - 11)]
    return {
        "months": len(returns),
        "annualizedPct": round(100 * (equity ** (12 / len(returns)) - 1), 2),
        "worstMonthEndDrawdownPct": round(100 * worst, 2),
        "negativeMonthsPct": round(100 * sum(r < 0 for r in returns) / len(returns), 2),
        "negativeRolling12MonthPct": round(100 * sum(r < 0 for r in rolling) / len(rolling), 2),
    }


def compare(rows, since):
    hold, trend, bills, dates = [], [], [], []
    prior_stock = False
    switches = 0
    cost = 0.001
    for i, (date, market, bill) in enumerate(rows):
        if i < 12 or date < since:
            continue
        trailing = rows[i - 12:i]
        stock = math.prod(1 + r for _, r, _ in trailing) > math.prod(1 + rf for _, _, rf in trailing)
        hold.append((1 + market) * (1 - cost if not hold else 1) - 1)
        trend.append((1 + (market if stock else bill)) * (1 - cost if stock != prior_stock else 1) - 1)
        bills.append(bill)
        switches += stock != prior_stock
        prior_stock = stock
        dates.append(date)
    return {
        "firstMonth": dates[0], "lastMonth": dates[-1], "switchesIncludingEntry": switches,
        "buyAndHold": stats(hold), "prior12MonthScreen": stats(trend), "bills": stats(bills),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path, help="Official F-F_Research_Data_Factors_CSV.zip")
    args = parser.parse_args()
    rows = load_months(args.zip)
    print(json.dumps({
        "inputSha256": hashlib.sha256(args.zip.read_bytes()).hexdigest(),
        "firstMonth": rows[0][0], "lastMonth": rows[-1][0],
        "fullMarket": stats([r for _, r, _ in rows]),
        "commonHistory": compare(rows, "192707"),
        "since2000": compare(rows, "200001") if rows[-1][0] >= "200012" else None,
    }, indent=2))


if __name__ == "__main__":
    main()
