# ClaudeBot paper executor runbook

ClaudeBot and Teststock use the shared [paper-only policy](../docs/data/execution-safety-mode.json). The repository is a research and simulation tool. Do not place, cancel, replace, exercise, or change broker orders, or move money. Account inspection, if independently authorized, is read-only. The user personally submits all live orders directly in Robinhood.

- Run paper desks on market data through the existing paper workflow. Never write simulated orders to live ledgers.
- Report proposals and protective-exit observations as information only. State the market data timestamp and whether positions or cash are broker-confirmed. If data is stale or unclear, report **No trade**, not an actionable instruction.
- A buy idea is not affordable unless the current broker-reported unleveraged buying power covers the full cash cost including fees and any applicable reservations. Do not use balances from public or simulated ledgers. No leverage, deposits, transfers, or multi-leg options suggestions.
- Existing real positions and orders belong to the user. Do not presume any open position has working protection; ask the user to review it in Robinhood if protection cannot be verified. Never silently cancel or replace it.
- The CLI governor is a broker-write deny gate, not a switch for unattended orders. A missing, malformed, or conflicting policy still blocks writes.
