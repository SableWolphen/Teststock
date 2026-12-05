#!/usr/bin/env node
/** Paper executor and read-only connectivity probes. Live orders are user-only. */
import crypto from 'node:crypto';
import {loadExecutionSafetyMode} from './execution-safety-mode.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const API_URL='https://api.openai.com/v1/responses';
const LIVE_SENTINEL='I_UNDERSTAND_REAL_ORDERS';
const READ_TOOLS=[
  'get_accounts','get_portfolio','get_equity_positions','get_equity_orders','get_equity_quotes',
  'get_equity_tradability',
  'get_option_positions','get_option_orders','get_option_chains','get_option_instruments','get_option_quotes',
  'get_advanced_orders'
];
function readIfExists(rel){try{return fs.readFileSync(path.join(ROOT,rel),'utf8');}catch{return null;}}
function readJson(rel){const v=readIfExists(rel);return v?JSON.parse(v):null;}
function config(){return readJson('.openai-mcp.json')||{};}
function executionMode(){
  const configuredDefault=String(config().default_execution_mode||'paper').trim().toLowerCase();
  const v=String(process.env.TESTSTOCK_EXECUTION_MODE||configuredDefault).trim().toLowerCase();
  if(!['paper','live'].includes(v)) throw new Error('TESTSTOCK_EXECUTION_MODE must be paper or live');
  return v;
}
function mcpUrl(){return process.env.OPENAI_MCP_SERVER_URL||config().server_url||'https://agent.robinhood.com/mcp/trading';}
function mcpToken(){const env=config().authorization_env||'ROBINHOOD_MCP_OAUTH_TOKEN';return process.env[env]||'';}
function extractText(response){
  const chunks=[];
  for(const item of response.output||[])if(item.type==='message'&&Array.isArray(item.content))for(const part of item.content)if(part.type==='output_text'&&typeof part.text==='string')chunks.push(part.text);
  return chunks.join('\n').trim();
}
function mcpCallNames(response){return (response.output||[]).filter(x=>x.type==='mcp_call').map(x=>x.name).filter(Boolean);}
function fingerprintOf(x){
  if(!x||typeof x!=='object')return null;
  for(const k of ['fingerprint','dispatchFingerprint','claimKey','id'])if(typeof x[k]==='string'&&x[k])return x[k];
  return null;
}
function selectAction(dispatch){
  if(!(dispatch?.chatgptShouldRun===true||dispatch?.executionNeeded===true))return null;
  const rows=[dispatch.pendingAction,...(dispatch.optionCandidates||[]),...(dispatch.indexOptionResolutionRequests||[]),...(dispatch.automaticStockCandidates||[]),...(dispatch.seedLaneCandidates||[]),...(dispatch.fallbackActions||[])];
  for(const action of rows){const fingerprint=fingerprintOf(action);if(fingerprint)return{fingerprint,action};}
  return null;
}
function refId(fingerprint){
  const b=Buffer.from(crypto.createHash('sha256').update(String(fingerprint)).digest().subarray(0,16));
  b[6]=(b[6]&15)|80;b[8]=(b[8]&63)|128;
  const h=b.toString('hex');return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);
}
function orderRefIds(fingerprint){
  return{
    primary:refId(fingerprint),
    protection:refId(fingerprint+':protection'),
    replacement:refId(fingerprint+':replacement')
  };
}
async function callResponses({instructions,input,tools,maxOutputTokens=3000,timeoutMs=480000,maxToolCalls=24}){
  const apiKey=process.env.OPENAI_API_KEY;
  if(!apiKey)throw new Error('authentication_error: OPENAI_API_KEY is not set');
  const body={model:process.env.OPENAI_MODEL||'gpt-5',instructions,input,tools,tool_choice:'auto',store:false,max_output_tokens:maxOutputTokens,max_tool_calls:maxToolCalls};
  const res=await fetch(API_URL,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+apiKey},body:JSON.stringify(body),signal:AbortSignal.timeout(timeoutMs)});
  if(!res.ok){const t=(await res.text().catch(()=>'' )).slice(0,400);throw new Error('OpenAI API error '+res.status+': '+t);}
  return res.json();
}
function remoteMcp(){
  const token=mcpToken();if(!token)throw new Error('authentication_error: ROBINHOOD_MCP_OAUTH_TOKEN is not set');
  return{
    type:'mcp',
    server_label:config().server_label||'robinhood-trading',
    server_url:mcpUrl(),
    authorization:token,
    allowed_tools:{tool_names:READ_TOOLS},
    require_approval:'never'
  };
}
function emitSuccess(x){process.stdout.write(JSON.stringify({is_error:false,...x})+'\n');}
function emitFailure(msg){process.stdout.write(JSON.stringify({is_error:true,error:msg})+'\n');process.stderr.write(msg+'\n');process.exitCode=1;}

async function runProbe(){
  const r=await callResponses({instructions:'Connectivity probe only.',input:'Reply READY only.',tools:[],maxOutputTokens:256,timeoutMs:60000,maxToolCalls:1});
  emitSuccess({mode:'probe',result:extractText(r)||'READY',model:r.model});
}
async function runMcpProbe(){
  const r=await callResponses({
    instructions:'Read-only Robinhood connectivity probe. Never modify broker state.',
    input:'Fetch account visibility, current positions and open orders using read-only tools only. Return a concise result.',
    tools:[remoteMcp()],maxOutputTokens:1200
  });
  emitSuccess({mode:'mcp-probe',result:extractText(r),mcp_calls:mcpCallNames(r),model:r.model});
}
function runtimeStatus(mode){return{mode,liveSentinelPresent:process.env.TESTSTOCK_LIVE_TRADING===LIVE_SENTINEL,mcpTokenPresent:Boolean(mcpToken()),apiKeyPresent:Boolean(process.env.OPENAI_API_KEY)};}
async function runPaper(){
  const dispatch=readJson('docs/data/execution-dispatch.json')||{};
  const selected=selectAction(dispatch);
  emitSuccess(selected?{...runtimeStatus('paper'),result:'PAPER_ACTION_READY',broker_write:false,fingerprint:selected.fingerprint,ref_ids:orderRefIds(selected.fingerprint),action:selected.action}:{...runtimeStatus('paper'),result:'NO_ACTION',broker_write:false});
}
try{
  const policy=loadExecutionSafetyMode();
  if(!policy.valid) throw new Error('PAPER_ONLY: shared safety policy is missing or invalid; no broker action taken');
  if(executionMode()!=='paper') throw new Error('LIVE_DISABLED: Teststock is paper-only; submit real orders yourself in Robinhood');
  if(process.argv.includes('--probe'))await runProbe();
  else if(process.argv.includes('--mcp-probe'))await runMcpProbe();
  else await runPaper();
}catch(e){emitFailure(String(e?.message||e));}
