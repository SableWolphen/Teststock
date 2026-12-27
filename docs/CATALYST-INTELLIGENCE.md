# Catalyst Intelligence — paper research

[Open the catalyst dashboard](catalyst-intelligence.html).

This extends Teststock's existing finalist news enrichment with a separate **market-wide, event-first** discovery and forward paper observation lane. It never modifies the execution dispatch, admission files, broker configuration, or legacy trading desks. It emits only NO_ACTION and does not submit orders.

## Sources and coverage

- Alpaca News: broad latest-news query, bounded to three 50-item pages in a 45-minute lookback. Classifies reported FDA approvals, contracts, guidance changes, earnings, buybacks, and M&A. Headlines are unverified reports, not authenticated announcements; tentative wording, adverse headlines, and ambiguous multiple-symbol attribution cannot initiate paper entries.
- SEC EDGAR latest 8-K feed (optional existing SEC_USER_AGENT): primary filing metadata, informational only; cannot start a paper observation. No scraping of private information.
- Alpaca IEX stock snapshots and one-minute bars: one batch per endpoint, up to ten unique symbols, prioritizing observation exits. Fresh provider market clock is mandatory. IEX is not consolidated coverage; no guarantee of real fillability. Alpaca news may be delayed depending on entitlement.

FDA-specific direct ingestion, issuer news releases, and options contract replay are future source integrations; this version does not claim complete coverage or direct FDA verification.

## Fixed research hypothesis (CATALYST_CONTINUATION_V1)

Positive single-symbol report within 30 minutes, stock price at least $5, fresh bid/ask and size, spread at most 0.3%, completed 1-minute breakout over preceding 20 bars with at least 2x average volume, event precedes breakout, no more than 1.5% chase. Reject conflicting adverse news. Only regular-session observations with ample time before the provider's actual close. Max two new hypothetical $10 observations per session, one per symbol/session. A fixed 30-minute observation uses the next observed executable-side bid strictly after target time (max ten-minute grace), plus an assumed 10 bps per-side slippage. No stop-order simulation or guarantee. Missing exits are UNKNOWN, not a gain or loss. The $10 hypothetical notional is a model convention, not an account recommendation. No trading allocation or account data is used.

Report completed independent episodes, observed net P&L, profit factor, average return, win rate, drawdown, unknown exits, decision reasons, news/source availability, and research coverage. The 1000-row retention ceiling blocks new observations rather than deleting evidence; a versioned archival policy is needed before reaching it. No automatic strategy promotion, no admitted performance evidence, no live trades. An independent evaluation after sufficient varied sessions is mandatory.

## Runtime

GitHub Actions schedules a scan every five minutes during a broad weekday US market envelope with extra evening scans and on relevant main pushes, also manual dispatch. Actual schedules can be delayed or dropped. Network reads have at most eleven-second per-request and 90-second overall deadlines including a 35-second public records budget; no new dependencies. The workflow publishes only its own research JSON, rejects corrupt existing ledgers and does not print credentials. Missing feeds are explicitly labeled; missing or truncated news blocks new hypothetical entries.

- Run locally: `node --test scripts/test-catalyst-intelligence.mjs`.
- Run Actions > Catalyst intelligence (paper research) > Run workflow on main.
- Existing ALPACA_API_KEY and ALPACA_API_SECRET are used for data only; optional SEC_USER_AGENT for SEC access.
- Inspect `docs/data/catalyst-intelligence.json` and the dashboard. Empty or unavailable data must not be interpreted as a profitable result.

References: [Alpaca News](https://docs.alpaca.markets/us/reference/news-3), [SEC RSS](https://www.sec.gov/about/rss-feeds), [SEC fair access](https://www.sec.gov/about/developer-resources).

## Contract disclosures

Each scheduled worker reuses the previous contract scan for up to 15 minutes. This is a bounded sample. No source guarantees immediate disclosure.

- Defense RSS and the three newest bulletins from the official site. The parser recognizes simple single-recipient award wording. Unparsed bulletins link to the original for review. Only timestamped, mapped Defense awards with a revenue comparison within the existing 30-minute news window can enter the paper checks directly. Headlines continue to be evaluated separately. After-hours releases will generally age out.
- SAM.gov Opportunities v2 award notices over four calendar dates, first 100 results. Add SAM_API_KEY as an Actions repository secret. Missing key disables only this source. Dates have no reliable intraday timestamp here.
- USAspending transactions, 100 highest amounts over seven dates and a separate sample 90–100 days back (narrower on retries) filtered for defense agencies. Obligations may be modifications. These and SAM notices are context only.
- SEC EDGAR 8-K metadata is informational. Company Facts provides annual US GAAP USD revenue from recent 10-K filings for up to twelve mapped issuers. Exact normalized names use a limited curated parent map. A contract amount divided by annual revenue is a scale comparison, not expected earnings. No estimated revenue is substituted.
- Contract results include both contract headlines and Defense observations. They are a subset of the main ledger. The same award may appear across sources. Never sum the displayed amounts.
