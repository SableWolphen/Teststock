import fs from 'node:fs';

const POLICY_URL = new URL('../docs/data/execution-safety-mode.json', import.meta.url);
export function loadExecutionSafetyMode(source = POLICY_URL) {
  let policy;
  try { policy = JSON.parse(fs.readFileSync(source, 'utf8')); } catch { /* fail closed */ }
  return Object.freeze({
    valid: policy?.schemaVersion === 1 && policy?.mode === 'PAPER_ONLY'
      && policy?.brokerWritesAllowed === false && policy?.manualOrderSubmission === 'USER_ONLY',
    mode: 'PAPER_ONLY',
    brokerWritesAllowed: false,
    manualOrderSubmission: 'USER_ONLY',
  });
}
