# How to read the ETF comparison

The forward experiment starts with a hypothetical $100 in cash. It uses fractional dollar allocations up to $25 per signal, in a fixed symbol order. It never recycles sale proceeds within a session. Actual account cash, positions and orders are separate.

On each new trading day, the model looks for an opening price at least 1% below the previous close. It simulates entry at the next five-minute open if the gap remains. It uses a 1% stop, the previous close as the recovery target after the entry bar, and a timed exit 20 minutes before close. Ambiguous bars favor the stop. An opening gap through the stop receives the worse opening price.

## Benchmarks and limits

- Cash earns zero in this model. Any actual interest would raise the benchmark.
- Fractional VOO is held from the first accepted open through the latest accepted close. This is price return only. Dividends and taxes are excluded.
- Base costs are 10 basis points per side. The strategy is also measured at 20 basis points per side. Both are assumptions.
- Only completed same-day observations qualify. Missing coverage can exclude a day. Backfilled replays stay separate.
- The preliminary screen requires 20 sessions and 20 trades. Net results must beat VOO and cash, remain positive at higher costs and remain positive without the best day under each cost model.

The screen never authorizes a trade. Missing evidence is unknown. Check the timestamp, sample size and closing drawdown before interpreting results. Intraday losses can be larger.
