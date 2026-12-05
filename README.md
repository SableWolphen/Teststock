# Teststock

For the additive, paused-by-default stock/options/crypto research runner, see [Safe trading bot](docs/SAFE-TRADING-BOT.md). It includes the five-minute workflow, repository/bulk ingestion, intraday breakout and volume checks, a 1.5% spread ceiling, offline settled-cash sizing and an $80 daily-loss gate; real orders remain disabled.

A mobile-first stock + options decision engine for finding small, defined-risk opportunities without forcing a trade every day.

## Performance evidence and loss controls

Stock qualification uses accepted shadow decisions and reconciled real journal rows with known returns. Rejected research remains diagnostic. All admission lanes derive real-fill statistics from journal rows rather than trusting cached summaries. Duplicate episodes count once, using the most adverse return; invalid dates and missing returns cannot add evidence. Negative average R across the last six stock outcomes suspends the affected setup even if its older average is positive. Options and crypto retain their separate suspension thresholds.

The stock generator and validator share minimum profitability thresholds, and validation covers micro probation, probation and full admission. Account risk overrides may tighten the hard limits only. Unknown equity cannot fall back to the fixed $80 loss cap. Stock sizing also respects the remaining aggregate risk budget.

New daily-bar stock paper outcomes include an explicit assumption of 10 basis points per side for spread/slippage and report sensitivity at 5, 10 and 20 basis points. These are research assumptions, not observed broker costs. Gap-through-stop losses may exceed one R; ambiguous daily entry/exit ordering stays unknown. Existing resolved records retain their original values and are labeled separately from new cost-adjusted samples. The 20-session daily-bar ledger remains swing research. Same-day stock qualification requires cost-adjusted same-session evidence; multi-session paper results and real swing trades cannot qualify a day-trading entry. Collecting sufficient intraday forward evidence remains necessary before that lane can qualify.

The scheduled safe-research publisher now collects same-session paper observations in `docs/data/stock-intraday-forward.json`. It tests one fixed `BREAKOUT_VOLUME_V1` setup: confirmed breakout plus at least 2x volume, a maximum 0.3% spread, bounded entry distance, two paper entries per session, a 2R target, a 60-minute holding limit and an exit ten minutes before the provider's actual close. Entry uses the observed ask and exit uses a later observed bid, with an additional assumed 5 bps of slippage per side. These are hypothetical prices; the collector has no broker transport or account authority. Gaps longer than ten minutes invalidate qualification evidence, and missed session exits stay unknown. The ledger reports independent net R, profit factor, drawdown in R, and coverage. Its evidence applies only to that exact setup version; it cannot qualify unrelated tournament setups or unlock live execution. Scheduling can be enabled/disabled through the existing research control; collection requires fresh stock data and an authoritative market close.

Unknown dollar P&L and execution measurements remain `null`. Performance reports expose known P&L and coverage separately. Replay follows provider pagination, measures horizons using elapsed time, excludes pre-fill/post-exit intervals, and leaves unavailable exit observations unknown. Sparse IEX bars and hypothetical shadow returns do not prove executable after-cost profits. Missing lot quantities, fees and complete fill histories still require broker reconciliation; this system never invents them. The canonical live-execution lock remains active.

## Financial Freedom planning

Open **Financial Freedom** in the app or `docs/financial-freedom.html` on the published desk. The shared planner replaces the old $100M page with a $10,000/month goal over 12 or 24 months, optional contributions, capital milestones, withdrawal capacity, inflation and loss scenarios. The $76.21 example is a historical app default, not a live balance. Browser-local inputs never feed trading size or admission. Published journal evidence is separate; missing P&L remains unknown. See [planning assumptions](docs/FINANCIAL-FREEDOM.md).

## The experience

The home screen answers one question first: **what should I do today?**

It returns one of:
- **TRADE CANDIDATE** — the stock, direction, entry trigger, invalidation, targets, and a qualified option structure passed the filters.
- **WATCH** — the underlying may be good, but timing/options or learning confirmations are not good enough yet.
- **WAIT** — keep cash; market regime, catalyst risk, trend quality, historical calibration, sector/intraday confirmation, or option pricing failed the protection rules.

## Decision engine

### Market regime
- SPY + QQQ trend scoring
- Risk-on / mixed / risk-off gate
- Bullish and bearish bias detection
- Directional trades are penalized when they conflict with the broad market

### Stock scoring
- ~20-day momentum
- ~60-day momentum
- 20/50/200-day trend
- RSI
- ATR and realized volatility
- Distance from recent highs and lows
- Bullish vs bearish score comparison
- Automatic entry trigger, invalidation, and two target levels

### Historical learning engine
The free GitHub Actions scan also loads roughly the last 1,000 calendar days of daily history and builds a walk-forward-like calibration of the same underlying signal family.

For the stock universe it:
- samples historical setups every ~10 trading days to reduce duplicated observations
- evaluates the next ~20 trading days without looking forward when forming the historical setup
- groups outcomes by bullish/bearish direction and score band
- reports sample count, directional win rate, average forward move and median forward move
- uses the matching historical score band as an additional confirmation/penalty for the current setup

This is an **underlying-signal calibration**, not a reconstruction of historical option fills or an options P/L backtest.

### Market breadth
The GitHub scan measures the percentage of the stock universe above its 20-, 50- and 200-day averages plus the percentage currently producing bullish signals. A directional setup receives an additional confirmation or penalty based on whether broad participation agrees with it.

### Sector confirmation
Each candidate is checked against a free sector/industry proxy such as SMH, XLK, XLF, XLE, XLV, XLY, XLC, XLP, XLI or XLU. A candidate is penalized when the relevant group is moving the other way.

### Intraday confirmation
The scheduled scan also downloads recent 15-minute IEX bars and checks:
- session VWAP
- opening-range high / low
- current 15-minute direction

A trade candidate can be downgraded to WATCH when the daily setup has not confirmed intraday.

### Historical signal validation
The core API still runs per-symbol historical validation and reports:
- historical sample count
- percentage of samples that moved in the expected direction over the next ~20 trading days
- average directional move

### Catalyst check
- Recent Alpaca news is fetched in one batched request for the top candidates
- Flags earnings/guidance, FDA/trial, investigations, offerings, M&A, bankruptcy/recall and similar event-risk language
- Positive-catalyst keywords can modestly improve a setup, while event risk is penalized

### Options engine
- Aggressive mode searches roughly 28–90 DTE; Balanced mode roughly 42–120 DTE
- Scans both calls and puts based on the underlying direction
- Compares long calls/puts with defined-risk debit spreads
- Evaluates delta, theta, gamma, IV, bid/ask width, break-even, expected move and payoff
- Calculates a model-based probability of finishing beyond breakeven; this is an approximation, not a guarantee
- Hard maximum-loss budget
- Rejects wide spreads, extreme IV, weak payoff, bad breakeven-to-expected-move relationships and over-budget structures
- Paginates the option chain instead of assuming the first page contains the best contract
- Scans the strongest candidates in parallel to reduce serverless latency
- No 0DTE / ultra-short default trades
- Separate XND/DJX index-options lane: QQQ/DIA provide direction proxies only; exact XND/DJX contracts must be resolved through Robinhood. Live bootstrap is disabled; separate exact-contract evidence and verified execution gates are required, and the canonical live lock remains active
- Index-option settlement metadata is explicit (XND PM-style, DJX AM-style); cash settlement/European exercise do not relax same-session exit, premium-risk, or liquidity rules

## Learning score / elite gate
The free static scan adds a second score on top of the core setup score. It considers:
- sector confirmation
- 15-minute confirmation
- market breadth alignment
- matching historical calibration win rate

A core TRADE CANDIDATE is downgraded to WATCH if too few independent learning confirmations agree. Very weak historical calibration can force WAIT.

## Evidence-first day-trading promotion

The live day-trading lane does not promote a stock setup from model score alone. A setup remains shadow-only until it has at least 100 independent resolved outcomes across 20 trading days, positive after-cost expectancy, and a profit factor of at least 1.25. Passing that bar permits only quarter-size micro probation. Larger probation requires at least 200 outcomes across 30 days, and normal size still requires positive Robinhood-confirmed real-fill evidence.

Options use a separate, stricter ledger. Shadow entries use the displayed ask and exits use the executable bid. New entries stop at 15:30 New York time and all paper positions are closed from 15:50 onward. The paper exit floor moves to break-even after a 20% gain, locks part of the gain after 35%, and trails the executable bid high-water mark after 50%. At least 50 independent option outcomes across 20 trading days with profit factor of at least 1.30 are required before quarter-size micro probation can become eligible.

XND/DJX use an additional **separate** index-options ledger. QQQ/DIA research can point Teststock toward a bullish or bearish index thesis, but it never counts as an XND/DJX fill. Index-option evidence counts only when the exact Robinhood-resolved contract is tracked using executable ask at entry and executable bid at exit. That lane also starts at `SHADOW_ONLY` and requires at least 50 independent exact-contract outcomes across 20 trading days with profit factor of at least 1.30 before micro probation.

Multiple same-day candidates speed observation, but do not replace evidence across distinct trading days and market conditions.

## Automatic past-pick tracking
When a generated result remains a TRADE CANDIDATE after the learning gates, Teststock stores it in `docs/data/trade-history.json`.

Later scheduled runs check the underlying daily bars and classify the setup as:
- `TARGET1`
- `TARGET2`
- `STOP`
- `MATURED_WIN`
- `MATURED_LOSS`
- `AMBIGUOUS` when the daily bar makes target/stop ordering unknowable

The webpage displays tracked count, resolved count, win rate, stops and recent picks. This measures the underlying trade thesis rather than exact historical option P/L.

## Free scheduled scanner
`.github/workflows/static-scan.yml` runs on a weekday schedule and can also be triggered manually. It uses GitHub Actions plus Alpaca's free data path to write:
- `docs/data/latest-50.json`
- `docs/data/latest-100.json`
- `docs/data/latest-200.json`
- `docs/data/latest-500.json`
- `docs/data/learning.json`
- `docs/data/trade-history.json`
- `docs/data/manifest.json`

The website reads those static files, so no paid server is required for the GitHub Pages version.

## Data quality

The free configuration uses:
- Alpaca IEX stock bars
- Alpaca `indicative` options data
- Alpaca News
- GitHub Actions for scheduled computation
- GitHub Pages for hosting

The core API also supports `opra` if a future Alpaca subscription provides it, but OPRA is not required for the free GitHub build.

## GitHub secrets
The scheduled scanner requires these repository Actions secrets:

```text
ALPACA_API_KEY=...
ALPACA_API_SECRET=...
```

The workflow explicitly uses the free indicative options feed. Never place those secrets in `docs/`, frontend JavaScript, or any committed file.

## Run locally

```bash
npm install
npm run dev
```

## Important

Teststock is a screening, historical-calibration and paper/outcome-tracking tool, not a guarantee of profit. Options can lose the entire amount at risk. Probability estimates, historical hit rates and historical calibration can be wrong, can be affected by survivorship/selection bias, and can change. The design deliberately allows **no trade** to be the best result.

## OpenAI execution safety and usage

The trigger monitor publishes a compact execution packet. Invoke the OpenAI executor only when both `chatgptShouldRun` and `pendingAction.isActionable` are true. Unchanged fingerprints, stale boards, expired entries and idle scans are suppressed.

Before any broker submission, the execution runtime must atomically claim the selected dispatch fingerprint in private state. One fingerprint may create at most one logical broker order. Ambiguous and partial submissions must be reconciled by client order ID and current broker state rather than retried as new orders. Routine price and order-status polling belongs in deterministic code, not an LLM session.

When multiple fresh buy triggers qualify, the execution packet ranks them, but each executor invocation preclaims and handles only one logical action. A failed candidate is left for a later freshly generated dispatch rather than creating an unclaimed second order in the same invocation. Stops and other position-protection events exclude all new buys until they are resolved.

The repository is **paper by default**. `TESTSTOCK_EXECUTION_MODE` defaults to `paper`, which can produce a broker-ready dry-run action but never calls Robinhood. Real orders require the user to set `TESTSTOCK_EXECUTION_MODE=live` and separately set `TESTSTOCK_LIVE_TRADING=I_UNDERSTAND_REAL_ORDERS`; live mode also requires `OPENAI_API_KEY` and a private `ROBINHOOD_MCP_OAUTH_TOKEN`. None of those live values are committed or enabled by the workflow defaults. The MCP tool allowlist excludes funding, transfers, withdrawals and option exercise.

## Safe Windows setup

See [Windows read-only monitor](docs/WINDOWS-MONITOR.md) for installation, Task Scheduler, private logs, supported authentication and go-live gates. The legacy live executor is now hard-disabled pending independent entry/exit and authorization verification; the older live-mode environment instructions above no longer enable orders.

Supported broker observations, private review handoffs, exact-contract option monitoring and fail-closed scanner diagnostics: [operating guide](docs/SUPPORTED-ENGINE-REVIEW.md).

### Paper trading and cash-only manual review

Both executor entry points fail closed under `docs/data/execution-safety-mode.json`.
They never submit or change broker orders. Open Robinhood yourself if you decide
to act; do not use the public dashboard for a live account balance.

For a stock or ETF idea, the offline command
`node scripts/manual-cash-review.mjs < private-input.json` checks arithmetic
only. Use fresh Robinhood **unleveraged** buying power, a maximum order cost
rather than a last-trade estimate, a fee estimate and any reservations not
already deducted. Required input fields: `assetClass` (`EQUITY`), `symbol`,
`unleveragedBuyingPowerCents`, `reservedCashNotReflectedCents`,
`maximumOrderCostCents`, `feeEstimateCents`, `balanceConfirmedByUser` (true)
and `observedAt` (ISO UTC). Keep that input private and out of the repository.
Passing is **not** a recommendation or proof that an order will fill.
