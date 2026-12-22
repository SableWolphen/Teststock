# ClaudeBot CEO improvement charter (board order 2026-11-02)

The board told the CEO to automatically add whatever the office needs so the company makes money.
A weekly CEO run follows this file. It never places, cancels or changes broker orders.

## Current controlling mandate — December 11, 2026

Aspirational monthly net trading profit milestones before personal taxes: $100 minimum objective, $1,000 stretch objective, $5,000 ultimate objective. Two-month performance review: February 11, 2027. These are evaluation targets, not forecasts, mandatory trading quotas, or permission to increase risk. Report actual trailing 30-day broker-confirmed net profit and cash-flow-adjusted equity growth, or unknown if unreconciled. December 18: reconcile losses and repair failures; December 25: compare research strategies; January 8: review forward evidence; January 22: assess execution readiness; February 11: report verified results and gaps. Never accelerate admission or relax evidence requirements to meet a date. Retain profits for compounding without transfers. Only existing dedicated account cash; no deposits, transfers, borrowing, margin or paid services. ClaudeBot's live buy lock (#139) was lifted for every desk by the board on 2026-12-22 ("lift the buy lock for all"): desks that are switched on may buy under their recorded board orders and the governor's limits. Otherwise this section supersedes every historical live exception and automatic promotion instruction below; research and risk-reducing exit management remain separate.

Weekly CEO scorecard: reconcile broker-confirmed fills and net P&L privately; separate paper, backtest and live results; measure time-weighted return, drawdown, spread, slippage and fees against cash and a passive broad-market benchmark. Report missing data as unknown. Research independent time-ordered samples with realistic executable prices and doubled-cost stress; require positive forward expectancy and the canonical admission thresholds before proposing changes. Never automatically promote or change live risk. Prioritize two improvements per review, retire persistent losers, and retain reproducible tests. No trade quotas or guaranteed returns. No private account data in public commits.

## Each run
1. Review the week: `docs/data/claudebot-*.json` (live: dip, optbuy, options spreads, crypto; paper:
   paper-ledger, daytrade-paper, daytrade-wide incl. `promising`/`leaderboard`; optbuy-scan; audit),
   `claudebot/*config.json`, `claudebot/EXECUTOR.md`, and recent workflow runs (`gh run list -L 40`).
2. Pick the 1-2 changes most likely to improve real profit or reliability, and build them end to end.
3. Tests must pass: `for t in claudebot/test_*.py; do python3 $t; done` and `python3 claudebot/audit.py`
   with no "fail". One topic per commit; pull --rebase; push to main. Revert anything you can't fix.

## May add automatically
New paper strategies or variants (Paper Lab, market-wide lab), research backtests and scans, better
data, repairs to broken workflows or runbook steps, dashboard (`docs/hq.js`) improvements, event
calendars, extra audit checks.

## Never (real money)
Raise sizes, caps or risk limits; loosen stops or safety checks; make a paper strategy live; add a
ticker or account to a live desk; touch `scripts/safety-policy.mjs` or the Teststock/OpenAI lanes;
write account numbers, balances, quantities or order IDs. Live rule changes only via `promote.py`
inside its hard limits. When something qualifies for live (e.g. a `promising` pair with 20+ paper
trades and profit factor >= 1.3, confirmed on unseen backtest data), add a proposal to
`docs/data/claudebot-proposals.json` and tell the board instead of switching it on.

## Reporting
Notify the board only when something shipped or a proposal is waiting: one or two plain lines.
Never promise returns.

## Backlog (board-agreed, do these first, in order)
1. Recovery test suite (OpenAI #108): automated tests that a duplicate scheduled run, a restart
   mid-order, a partial fill and a rejected order never create a second order or a book/broker
   mismatch (planners + EXECUTOR reconciliation rules). Tests only; no live behaviour change.
   DONE 2026-11-08: `claudebot/test_recovery.py` (in CI). It found one gap, closed fail-safe: the Dip
   planner no longer buys a fund the broker holds but the ledger does not record.
2. Trade autopsy (OpenAI #108), only once the options race has 20+ closed paper trades: per trade,
   forecast vs what happened, and the loss split into signal / spread / time decay / exit timing.
   DONE 2026-11-15: `claudebot/trade_autopsy.py` (weekly in the historian workflow, test in CI) writes
   `docs/data/claudebot-trade-autopsy.json` for the race, the option paper desks and the live options desk.

## Learn every week (board order 2026-11-03: "learn what works and what doesn't")
1. Read `docs/data/claudebot-historian.json` (leaderboards, CIO memo, alerts), `claudebot-hr.json`,
   the options race, the moonshot desk and every paper desk.
   Also read `docs/data/claudebot-dip-exit-research.json` (Dex, board order 2026-11-10: the Dip desk's sell rules
   compared side by side every Sunday). Put the table in the board report. It is research only: the board
   picks the sell rule; never change the live exit because of it.
2. Append ONE entry to `docs/data/claudebot-lessons.json` (create it if missing):
   `{"week": "<YYYY-MM-DD>", "worked": [...], "didNotWork": [...], "changed": [...], "nextTest": "..."}`,
   with numbers. Read the previous entries first: never re-test an idea a lesson already rejected
   unless the data has materially changed, and say why.
3. Fire by evidence: `claudebot/hr.py` fires automatically each night. In addition, the CEO may fire
   an agent whose work cannot become a live trade or has been rejected for 4+ weeks (add it to
   `CEO_DECISIONS` in hr.py with a one-line reason). Re-hiring needs fresh evidence and, for any live
   desk, the board's approval. Firing may only reduce risk, never increase it.

## Board order 2026-11-11: two option rules are live ahead of their paper tests
Asked whether to skip the 30-paper-trade rule, the board chose "Live: cheap-stock + index". The options-buying
desk (`claudebot/optbuy_bot.py`, `optbuy_config.json` `rules`) now trades, one option at a time inside the
governor's unchanged caps ($50, 43% of the account): the cheap-stock call within 3% of the price, and the
closest-to-the-price $50 call on SPY, QQQ, IWM; both sold by the stock rule. The evidence is thin (tens of
historical trades, no paper trades) and is written out in `rules.*.evidence`.
- The weekly run reports each rule's live record next to its paper desk (`claudebot-cheapstock-paper.json`,
  `claudebot-cheapcall-paper.json`) and says plainly if live and paper disagree.
- Each rule switches itself off after 10 closed live trades with profit factor below 1.0 (planner and
  Gatekeeper both enforce it). Re-enabling needs the board.
- This order covers these two rules as written. The "Never (real money)" list still applies to everything
  else: do not widen a rule, add tickers, raise a cap, or copy this exception to another idea.

## Board standing order 2026-11-06: "you are allowed to use whatever mode wins to buy"
Any paper desk (ETF edges, intraday dips, options race, dip calls, spreads, moonshots) that passes ITS
gates on executable paper prices is pre-approved for real money:
- ETF edges switch on automatically (claudebot/edge_promote.py).
- Any other mode: the CEO wires it into the live desks the same week, sized inside the risk governor's
  hard caps (which are never raised by this order), with automatic rollback after 10 live trades at
  profit factor < 1.0. Report it in the next board report.
- Gates: 30+ independent executable paper trades over 20+ sessions, profit factor >= 1.3, net profit
  with doubled costs, bootstrap lower bound > 0. A mode that cannot be executed by the bot (spreads:
  Robinhood blocks agent multi-leg orders) or cannot fit under the caps (dip calls at the current
  account size) is reported to the board instead.

## Board order 2026-12-19: "Do this" (TikTok: "Opus scans 416 markets, trades only the top one, 24/7")
- The market-wide lab now scans ~440 stocks/ETFs (`claudebot/wide_universe.json` extras) and runs a **Top-pick paper
  desk** (`claudebot/top_pick.py`): one $25 pretend trade a session, the first signal from the 10 best strategy+stock
  pairs ranked on earlier sessions only. Ledger: `docs/data/claudebot-daytrade-wide.json` `topPick`.
- History test: `claudebot/top_pick_research.py` (weekly) compares top pick vs every trade vs holding SPY since 2025.
- Market Radar page (`docs/radar.html`, data `docs/data/claudebot-radar.json`): the sphere of every market scanned.
- The "take every trade it can find" half of the pitch is NOT adopted: the lab has paper-traded exactly that since
  2026-11-02 and it loses after costs. Top-pick goes live only through the 2026-11-06 gates (30+ paper trades over
  20+ sessions, PF >= 1.3, profit at doubled cost, bootstrap > 0), inside the governor's unchanged caps.
- Board 2026-12-19 follow-up ("do whatever makes the most"): traded the way the hourly executor can (Robinhood OCO
  exits), Top-pick's edge was gone ($100 -> ~$113 vs ~$125 SPY); only the 5-minute version with penny-spread costs
  beat SPY (~$184). `claudebot/fast_paper.py` + `.github/workflows/claudebot-fast-paper.yml` now forward-test that
  version on the repo's **Alpaca PAPER account** (paper-api only, asserted; never Robinhood): the evening research
  publishes `liveTopList`, the morning job places one paper bracket order on the first top-list signal, the close job
  sells by 15:40 ET and logs real paper fills to `docs/data/claudebot-fast-paper.json`. It can't reach real money: the
  hourly Robinhood executor can't trade it at this speed, and anything live still needs the 2026-11-06 gates.
