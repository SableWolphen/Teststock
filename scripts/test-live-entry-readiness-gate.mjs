import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';
const source=fs.readFileSync(new URL('./chatgpt-executor.mjs',import.meta.url),'utf8');
test('all executable paths check the shared policy before connectivity or paper dispatch',()=>{
 const start=source.lastIndexOf('try{');
 const gate=source.indexOf('const policy=loadExecutionSafetyMode()',start);
 assert.ok(gate>start);
 for (const path of ['await runProbe()', 'await runMcpProbe()', 'await runPaper()']) assert.ok(source.indexOf(path,gate)>gate);
});
test('no live executor or claim-before-submit path remains',()=>{
 assert.doesNotMatch(source,/function runLive|CLAIMED_BEFORE_SUBMIT|LIVE_WRITE_TOOLS/);
 assert.match(source,/LIVE_DISABLED/);
});
