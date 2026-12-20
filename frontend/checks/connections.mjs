import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_CONNECTION_APP_URL||'http://127.0.0.1:5175/';
await mkdir('checks/artifacts',{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[];
const connection=(status='disconnected',extra={})=>({id:'email-primary',source_type:'email',label:'[合成] 校园邮箱',status,last_success_at:null,coverage_note:'只覆盖指定日期和条数；附件未读取。',...extra});
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],requests=[];
 const state={mode:'fixture',rows:[connection()],features:{items:'not_implemented',schedule:'not_implemented',chat:'unavailable'},...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;requests.push(route.request().method()+' '+path);
  let status=200,json;
  if(path==='/api/capabilities'){status=state.capFailure||200;json=status===200?{data_mode:state.capMode||state.mode,features:state.features}:{error:{message:'CAPABILITY_TEST_FAILURE'}};}
  else if(path==='/api/connections'){
   if(state.delay)await new Promise(resolve=>setTimeout(resolve,state.delay));
   status=state.failure||200;json=status===200?(state.payload??{items:state.rows,data_mode:state.mode}):{error:{message:'CONNECTION_TEST_FAILURE'}};
  }else if(path==='/api/sync/status')json={status:'idle',mode:state.mode,last_success_at:null,demo_reference_at:null,error:null};
  else if(path==='/api/items')json={items:[],data_mode:state.mode,total:0};
  else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json});
 });
 try{
  await page.goto(base+'#settings/sources',{waitUntil:'networkidle'});
  await page.waitForFunction(()=>document.querySelector('[data-connections-refresh]')?.disabled===false);
  await run(page,state,requests);
  assert.deepEqual(errors,[]);
  assert.ok(requests.every(value=>value.startsWith('GET ')),'Status inspection must never write, sync or send');
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
try{
 await scenario({mode:'real',rows:['not_configured','connected','syncing','error','disconnected','future'].map((status,index)=>connection(status,{id:'s'+index,source_type:status==='disconnected'?'manual':'email',last_success_at:index===1?'2026-12-07T09:30:00+08:00':null}))},async page=>{
  const labels=await page.locator('.connection-status').allTextContents();
  assert.deepEqual(labels,['未配置','已连接','读取中','读取出错','已断开','未知状态']);
  assert.match(await page.locator('.connection-row').nth(1).innerText(),/2026\/12\/07 09:30:00/);
  assert.match(await page.locator('.connection-row').nth(0).innerText(),/尚无成功读取记录/);
  assert.equal(await page.locator('.connection-row').count(),6);
 });results.push('All five connection states and unknown status remain distinct; timestamps use Asia/Shanghai');
 await scenario({
  mode:'real',
  features:{items:'ready',schedule:'ready',website:'ready'},
  rows:[connection('connected',{last_success_at:'2026-12-18T09:30:00+08:00'}),{
   id:'website-public',source_type:'website',label:'Public websites',status:'connected',
   last_success_at:'2026-12-18T09:31:00+08:00',
   coverage_note:'Read-only website sync completed for the configured pages. Public page visible text only; images, audio and attachments are not recognised. Configured pages: 3.',
  }],
 },async page=>{
  const website=page.locator('[data-connection-id=website-public]');
  assert.equal(await website.count(),1);
  assert.match(await website.innerText(),/Public websites/);
  assert.match(await website.locator('.connection-status').innerText(),/已连接/);
  assert.match(await website.locator('.connection-coverage').innerText(),/Configured pages: 3/);
  assert.match(await website.locator('.connection-coverage').innerText(),/images, audio and attachments are not recognised/);
  assert.equal(await website.locator('[data-sync-start=website-public]').isDisabled(),false);
 });results.push('Website sources show their own connected status, configured-page count and visible-text-only coverage without claiming attachment recognition');
 await scenario({
  mode:'real',
  features:{items:'ready',website:'ready'},
  rows:[{
   id:'website-public',source_type:'website',label:'Public websites',status:'error',
   last_success_at:'2026-12-18T09:31:00+08:00',
   coverage_note:'Latest website sync failed; previous successful coverage may be incomplete. Configured pages: 3.',
  }],
 },async page=>{
  const website=page.locator('[data-connection-id=website-public]');
  assert.match(await website.locator('.connection-status').innerText(),/读取出错/);
  assert.match(await website.locator('.connection-coverage').innerText(),/previous successful coverage may be incomplete/);
  assert.equal(await website.locator('[data-sync-start=website-public]').isDisabled(),false);
 });results.push('Website fetch failure preserves the last-read caveat and leaves only explicit retry available');
 await scenario({},async(page,state)=>{
  assert.match(await page.locator('.connection-mode').innerText(),/合成演示数据.*不代表真实邮箱已连接/);
  assert.match(await page.locator('.connection-features').innerText(),/尚未实现/);
  assert.match(await page.locator('.connection-features').innerText(),/暂不可用/);
  assert.match(await page.locator('.connection-features').innerText(),/未说明/);
  await page.locator('.api-settings-menu a[href="#settings"]').click();
  await page.waitForSelector('.personal-time .empty');
  assert.match(await page.locator('.empty').innerText(),/尚未开放个人时间/);
  await page.locator('.api-settings-menu a[href="#settings/sources"]').click();
  await page.waitForSelector('.connection-mode');
  assert.equal(state.rows.length,1);
 });results.push('Fixture is explicit; sources remain reachable while schedule and items are not implemented');
 await scenario({capFailure:404},async page=>{
  assert.match(await page.locator('.connection-settings').innerText(),/未提供能力说明/);
  assert.equal(await page.locator('.connection-row').count(),1);
 });results.push('Legacy capabilities 404 does not hide the independently available connections endpoint');
 await scenario({capFailure:503},async page=>{
  assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/CAPABILITY_TEST_FAILURE/);
  assert.equal(await page.locator('.connection-row').count(),1);
 });results.push('Capability failure stays visible and does not discard valid source status');
 await scenario({failure:503},async(page,state)=>{
  assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/CONNECTION_TEST_FAILURE/);
  assert.equal(await page.locator('.connection-row').count(),0);
  state.failure=null;await page.locator('[data-connections-refresh]').click();
  await page.waitForSelector('.connection-row');
 });results.push('Source errors never become empty success or demo fallback; explicit refresh recovers');
 await scenario({failure:404},async page=>{
  assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/未提供来源状态接口/);
  assert.equal(await page.locator('.connection-row').count(),0);
 });results.push('Missing connection endpoint is distinct from an empty configured source list');
 await scenario({rows:[]},async page=>{
  assert.match(await page.locator('.connection-list').innerText(),/未返回任何来源.*不代表已连接/);
  assert.equal(await page.locator('[role=alert]').count(),0);
 });results.push('Empty sources cannot imply a successful mailbox read or no new messages');
 await scenario({mode:'real',rows:[connection('connected')]},async(page,state)=>{
  state.delay=300;state.failure=503;await page.locator('[data-connections-refresh]').click();
  await page.waitForFunction(()=>document.querySelector('[data-connections-refresh]')?.disabled===true);
  assert.match(await page.locator('.connection-status').innerText(),/当前状态待核查/);
  await page.waitForSelector('.connection-settings [role=alert]');
  assert.match(await page.locator('.connection-status').innerText(),/当前状态待核查（上次：已连接）/);
  assert.match(await page.locator('.connection-settings').innerText(),/本次读取失败/);
  state.failure=null;state.delay=0;state.rows=[connection('disconnected')];await page.locator('[data-connections-refresh]').click();
  await page.waitForFunction(()=>document.querySelector('.connection-status')?.textContent==='待首次同步');
 });results.push('Loading and failed refresh visibly invalidate old connected status; recovery replaces the snapshot');
 for(const payload of [{items:null,data_mode:'fixture'},{items:[connection(),connection()],data_mode:'fixture'},{items:[connection('connected',{last_success_at:'yesterday'})],data_mode:'fixture'},{items:[connection('connected',{status:[]})],data_mode:'fixture'},{items:[],data_mode:'simulation'},{items:[],data_mode:['fixture']}]){
  await scenario({payload},async page=>{
   assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/来源状态/);
   assert.equal(await page.locator('.connection-row').count(),0);
  });
 }results.push('Malformed arrays, duplicate IDs, dates, status types and modes fail visibly');
 for(const capMode of ['fixture','real']){
  await scenario({capMode,payload:{items:[connection('connected')]}},async(page,state)=>{
   assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/来源状态/);
   assert.equal(await page.locator('.connection-row').count(),0,'Missing source mode must not display a connected source');
   assert.equal(await page.locator('.connection-mode').count(),0,'Do not infer source mode from capabilities');
   state.payload={items:[connection('disconnected')],data_mode:capMode};
   await page.locator('[data-connections-refresh]').click();
   await page.waitForSelector('.connection-row');
   assert.equal(await page.locator('.connection-status').innerText(),'待首次同步');
   assert.match(await page.locator('.connection-mode').innerText(),capMode==='fixture'?/合成演示数据.*不代表真实邮箱已连接/:/真实数据模式/);
  });results.push(`Missing connections.data_mode is rejected with ${capMode} capabilities; explicit valid response recovers`);
 }
 await scenario({rows:[connection('connected')]},async(page,state)=>{
  state.payload={items:[connection('connected')]};
  await page.locator('[data-connections-refresh]').click();
  await page.waitForSelector('.connection-settings [role=alert]');
  assert.match(await page.locator('.connection-status').innerText(),/当前状态待核查（上次：已连接）/);
  assert.match(await page.locator('.connection-settings').innerText(),/本次读取失败/);
 });results.push('A mode-less refresh invalidates a previously connected snapshot instead of confirming it');
 await scenario({capMode:'real'},async page=>{
  assert.match(await page.locator('.connection-settings [role=alert]').innerText(),/数据模式不一致/);
  assert.match(await page.locator('.connection-status').innerText(),/待核查/);
 });results.push('Conflicting data modes cannot be presented as a verified connection');
 await scenario({rows:[connection('connected',{label:'<img src=x onerror="window.bad=1">',coverage_note:'<script>window.bad=1</script>'})]},async page=>{
  assert.equal(await page.locator('.connection-settings img,.connection-settings script').count(),0);
  assert.equal(await page.evaluate(()=>window.bad),undefined);
  assert.match(await page.locator('.connection-row').innerText(),/<script>/);
 });results.push('Source labels and coverage are rendered as text, including untrusted HTML');
 await scenario({rows:[connection('syncing')]},async(page,state,requests)=>{
  const before=requests.filter(value=>value==='GET /api/connections').length;
  state.rows=[connection('connected')];
  await page.waitForFunction(()=>document.querySelector('.connection-status')?.textContent==='已连接',{},{timeout:8500});
  assert.ok(requests.filter(value=>value==='GET /api/connections').length>before);
  state.rows=[connection('syncing')];await page.locator('[data-connections-refresh]').click();
  await page.waitForFunction(()=>document.querySelector('.connection-status')?.textContent==='读取中');
  await page.locator('.api-settings-menu a[href="#settings/appearance"]').click();
  await page.waitForSelector('.connection-settings [aria-label="外观与体验"]');
  const after=requests.filter(value=>value==='GET /api/connections').length;
  await page.waitForTimeout(5200);
  assert.equal(requests.filter(value=>value==='GET /api/connections').length,after);
 });results.push('Syncing status refreshes with GET only and polling stops outside the sources page');
 await scenario({delay:300},async(page,state)=>{
  await page.locator('[data-connections-refresh]').click();
  await page.locator('.api-settings-menu a[href="#settings/appearance"]').click();
  await page.waitForTimeout(600);
  assert.match(await page.locator('.settings-section h2').innerText(),/外观与体验/);
  assert.equal(await page.locator('.connection-row').count(),0);
 });results.push('Late source responses never overwrite another settings section');
 await scenario({rows:[connection('error',{label:'很长的来源名称'.repeat(25),coverage_note:'很长的覆盖说明'.repeat(50)})]},async page=>{
  for(const theme of ['dark','light']){
   await page.locator(`[data-theme-choice=${theme}]`).click();
   await page.screenshot({path:`checks/artifacts/connections-${theme}-desktop.png`,fullPage:true});
  }
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No mobile overflow');
  await page.locator('.api-settings-menu a[href="#settings/appearance"]').focus();
  await page.keyboard.press('Enter');await page.waitForURL(/#settings\/appearance$/);
  await page.locator('.api-settings-menu a[href="#settings/sources"]').focus();
  await page.keyboard.press('Enter');await page.waitForSelector('.connection-row');
  await page.screenshot({path:'checks/artifacts/connections-light-mobile.png',fullPage:true});
 });results.push('Both themes retain existing settings styling; long source text and keyboard navigation work at 390px');
 await writeFile('checks/artifacts/connections-results.json',JSON.stringify({result:'passed',checks:results,scope:'Controlled synthetic responses; no real mailbox/model or outbound sends'},null,2));
 console.log(JSON.stringify({result:'passed',groups:results.length,checks:results},null,2));
}finally{await browser.close();}
