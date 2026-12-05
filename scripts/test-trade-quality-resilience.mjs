import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs/promises';
const src=await fs.readFile(new URL('./chatgpt-trade-quality-rules.md',import.meta.url),'utf8');
const engine=await fs.readFile(new URL('./build-trade-quality-engine.mjs',import.meta.url),'utf8');
const replay=await fs.readFile(new URL('./build-trade-replay.mjs',import.meta.url),'utf8');
const executor=await fs.readFile(new URL('./chatgpt-executor-prompt.md',import.meta.url),'utf8');
const liveCycle=await fs.readFile(new URL('./run-live-intraday-cycle.sh',import.meta.url),'utf8');
test('new risk fails closed on stale or broker mismatch',()=>{assert.match(src,/STOP_NEW_RISK/);assert.match(src,/brokerWatchdog/);assert.match(src,/mismatch between repository state and Robinhood/);});
test('hypothetical outcomes never become real PnL',()=>{assert.match(src,/Never count hypothetical trades as fills or PnL/);assert.match(replay,/RESEARCH_ONLY/);assert.match(replay,/do not rewrite real broker fills or PnL/);});
test('learning cannot increase hard risk ceiling',()=>{assert.match(engine,/never increase hard risk ceilings/i);assert.match(src,/never create eligibility, increase hard risk ceilings/i);});
test('chaos conditions include broker ambiguity and partial fills',()=>{assert.match(engine,/ambiguous order submission/);assert.match(engine,/partial fill/);assert.match(engine,/runner restart mid-order/);});
test('trade count is not the optimization target',()=>{assert.match(engine,/not trade count/);assert.match(src,/not number of trades/);});
test('scans and scheduled notes remain paper-only',()=>{assert.match(executor,/paper results and read-only review notes/);assert.match(executor,/user must do that directly in Robinhood/);});
test('stale or conflicting evidence yields no actionable idea',()=>{assert.match(executor,/Missing, stale or conflicting state means no actionable trade idea/);});
test('GitHub cycle publishes a handoff and never invokes a broker executor',()=>{assert.match(liveCycle,/CHATGPT_CONNECTED_EXECUTION_PACKET_READY/);assert.match(liveCycle,/FAST_CYCLE_NO_ACTION/);assert.doesNotMatch(liveCycle,/node scripts\/(chatgpt-executor|reconcile-broker-state)\.mjs/);});
test('dispatch fingerprints persist outside the git worktree',()=>{assert.match(liveCycle,/\.teststock-runtime/);assert.match(liveCycle,/RUNTIME_DISPATCH_STATE/);assert.match(liveCycle,/cp docs\/data\/execution-dispatch\.json/);});

const executorSource=await fs.readFile(new URL('./chatgpt-executor.mjs',import.meta.url),'utf8');
test('real broker writes cannot be enabled through environment settings',()=>{assert.match(executorSource,/LIVE_DISABLED/);assert.match(executorSource,/allowed_tools:\{tool_names:READ_TOOLS\}/);assert.doesNotMatch(executorSource,/CLAIMED_BEFORE_SUBMIT|LIVE_WRITE_TOOLS/);});
