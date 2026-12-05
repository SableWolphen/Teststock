# What Teststock must beat

Teststock remains a paper-only experiment. Neither this historical comparison nor
the forward screen authorizes orders or establishes dependable monthly income.

## Long-run cross-check

The [Kenneth French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/Data_Library/f-f_factors.html)
publishes a value-weighted U.S. market proxy using CRSP and one-month Treasury-bill
returns. This is broader than the S&P 500 and is not the return of an investable
fund. Reconstruct monthly nominal market total return as Mkt-RF + RF. The September
2026 file has 1,203 consecutive monthly observations from July 1926 through
September 2026. The market proxy compounded at **10.36% per year**, but **37.07% of
months were negative**, and the worst month-end drawdown was **83.65%**. This is
not a spending rate, forecast, or strategy profit.

A simple research challenger holds the market proxy in a month only when its
return over the **prior 12 completed months** exceeded Treasury bills over the
same span; otherwise it earns the bill proxy. The comparison charges 0.10% on
stock entry or exit (including initial entry) and does not assume liquidation at
the end; it excludes taxes and fund fees. Comparison windows reset positions and
use prior available months for the first signal.

| Period | Hold annualized | Challenger annualized | Hold worst drawdown | Challenger worst drawdown |
| --- | ---: | ---: | ---: | ---: |
| July 1927 to September 2026 | 10.26% | 9.84% | 83.65% | 44.50% |
| January 2000 to September 2026 | 8.48% | 8.13% | 50.31% | 23.61% |

The challenger reduced peak-to-trough losses in these comparisons but did not
beat holding the market on return. It was not deployed. The second window
overlaps the first and is not an independent forward test. Monthly observations
hide intramonth losses. The study covers one U.S. data source and one fixed
alternative; it is not an exhaustive strategy search or live fill model.

Reproduce from the official
[monthly CSV ZIP](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip):

```sh
python3 scripts/market-history-audit.py F-F_Research_Data_Factors_CSV.zip
```

September 2026 ZIP SHA-256:
`b03d39e4bb253dda0f14893db3b78e64b40b8d6549a0fc0fd4111dae84c98618`.
The publisher revises the file; different vintages can return different results.

## Short-run forward screen

Keep the intraday rules unchanged. Score only the frozen forward paper ledger
based on new sessions: at least 20 observed sessions and 20 simulated trades,
greater net P&L than both price-only VOO and zero-yield cash, positive net P&L
under the higher spread/slippage assumption, and profit remaining when the
single best day is excluded under each cost assumption. The screen uses the
same $100 starting paper capital and shows the reported max session-close
drawdown separately. These thresholds are a preliminary filter, not statistical
proof; historical replay, a partial ledger, or a passing screen cannot establish
live reliability. Check data quality, position sizing and genuinely independent
future results before drawing any further conclusion. The long-run market data
do not stand in for the short-run VOO comparison.
