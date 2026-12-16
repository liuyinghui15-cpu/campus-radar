import { chromium } from 'playwright';
import assert from 'node:assert/strict';

const base=process.env.BAYMUSE_CONNECTION_APP_URL||'http://127.0.0.1:5175/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const email={id:'email-primary',source_type:'email',label:'校园邮箱',status:'disconnected',last_success_at:null,coverage_note:'仅覆盖配置范围'};
const website={id:'website-public',source_type:'website',label:'校园网站',status:'disconnected',last_success_at:null,coverage_note:'仅覆盖已配置页面'};
async function scenario(options,run){
 const page=await browser.newPage(),requests=[],counts={post:0,status:0},errors=[];
 const state={rows:[email],mode:'real',syncReply:null,statusReply:null,...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
  requests.push({method,path,search:url.search,body:request.postDataJSON()});
  let status=200,json;
  if(path==='/api/capabilities')json={data_mode:state.mode,features:{items:'ready',website:'ready'}};
  else if(path==='/api/connections')json={items:state.rows,data_mode:state.mode};
  else if(path==='/api/sync'&&method==='POST'){
   counts.post++;
   if(state.losePost)return route.abort();
   json=state.syncReply;status=202;
  }
  else if(path==='/api/sync/status'){
   if(!counts.post)json={status:'idle',mode:state.mode,last_success_at:null,demo_reference_at:null,error:null};
   else{
    counts.status++;
    if(state.releaseStatus)await state.releaseStatus;
    json=typeof state.statusReply==='function'?state.statusReply(counts.status,url.searchParams.get('connection_id')):state.statusReply;
   }
  }else if(path==='/api/items')json={items:[],data_mode:state.mode,total:0};
  else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  try{await route.fulfill({status,json});}
  catch(error){if(!request.failure())throw error;}
 });
 try{
  await page.goto(base+'#settings/sources',{waitUntil:'networkidle'});
  await page.waitForFunction(()=>document.querySelector('[data-connections-refresh]')?.disabled===false);
  await run(page,state,requests,counts);
  assert.deepEqual(errors,[]);
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
try{
 await scenario({rows:[email],syncReply:{job_id:'email-job-1',status:'running',connection_id:'email-primary'},statusReply:(n,id)=>({status:n===1?'running':'succeeded',mode:'real',connection_id:id,job_id:'email-job-1',last_success_at:n===1?null:'2026-12-16T10:00:00+08:00',demo_reference_at:null,error:null})},async(page,state,requests,counts)=>{
  const row=page.locator('[data-connection-id="email-primary"]');
  assert.match(await row.innerText(),/待首次同步/);
  assert.equal(await row.locator('[data-sync-start]').innerText(),'开始首次同步');
  await row.locator('[data-sync-start]').click();
  await page.getByText('来源读取已完成').waitFor();
  assert.equal(counts.post,1);
  assert.deepEqual(requests.find(r=>r.method==='POST').body,{connection_id:'email-primary'});
  assert.ok(requests.some(r=>r.method==='GET'&&r.search==='?connection_id=email-primary'));
 });
 console.log('PASS: configured disconnected email can start its first sync and follows the returned job');

 await scenario({rows:[email,website],syncReply:{job_id:'active-email-job',status:'running',connection_id:'email-primary'},statusReply:{status:'succeeded',mode:'real',connection_id:'email-primary',job_id:'active-email-job',last_success_at:'2026-12-16T10:00:00+08:00',demo_reference_at:null,error:null}},async(page,state,requests,counts)=>{
  await page.locator('[data-connection-id="website-public"] [data-sync-start]').click();
  await page.getByText('来源读取已完成').waitFor();
  assert.deepEqual(requests.find(r=>r.method==='POST').body,{connection_id:'website-public'});
  assert.ok(requests.some(r=>r.method==='GET'&&r.search==='?connection_id=email-primary'));
  assert.match(await page.locator('[data-connection-id="email-primary"]').innerText(),/来源读取已完成/);
  assert.equal(counts.post,1);
 });
 console.log('PASS: conflict follows the backend-reported active connection instead of the requested source');

 await scenario({rows:[email],losePost:true,statusReply:{status:'idle',mode:'real',connection_id:'email-primary',job_id:null,last_success_at:null,demo_reference_at:null,error:null}},async(page,state,requests,counts)=>{
  await page.locator('[data-sync-start]').click();
  await page.getByText('核查未发现进行中的同步').waitFor();
  assert.equal(counts.post,1);
  assert.equal(counts.status,1);
  await page.waitForTimeout(200);
  assert.equal(counts.post,1,'uncertain POST must never be resent automatically');
 });
 console.log('PASS: uncertain POST result triggers GET-only reconciliation and no automatic retry');

 const emailRunning={status:'running',mode:'real',connection_id:'email-primary',job_id:'email-job-2',last_success_at:null,demo_reference_at:null,error:null};
 await scenario({rows:[email],syncReply:emailRunning,statusReply:emailRunning},async(page,state,requests,counts)=>{
  const {promise,resolve}=Promise.withResolvers();
  state.releaseStatus=promise;
  const check=page.locator('[data-sync-check]');
  try{
   await Promise.all([
    page.waitForRequest(request=>request.url().includes('/api/sync/status?connection_id=email-primary')),
    page.locator('[data-sync-start]').click(),
   ]);
   await check.click();await check.click();
   assert.equal(counts.status,1,'repeated clicks must not create concurrent status reads');
  }finally{resolve();}
  await page.getByText('同步仍在运行').waitFor();
  await page.locator('.api-settings-menu a[href="#settings/appearance"]').click();
  await page.waitForTimeout(1700);
  assert.equal(counts.status,1,'leaving the sources page must stop scheduled status polling');
 });
 console.log('PASS: status checks are mutually exclusive and scheduled polling stops when leaving the page');

 await scenario({syncReply:emailRunning,statusReply:emailRunning},async(page,state,requests,counts)=>{
  const {promise,resolve}=Promise.withResolvers();
  state.releaseStatus=promise;
  const isStatus=request=>request.url().includes('/api/sync/status?connection_id=email-primary');
  try{
   await Promise.all([page.waitForRequest(isStatus),page.locator('[data-sync-start]').click()]);
   await Promise.all([
    page.waitForEvent('requestfailed',{predicate:isStatus}),
    page.locator('.api-settings-menu a[href="#settings/appearance"]').click(),
   ]);
  }finally{resolve();}
  await page.waitForTimeout(1700);
  assert.equal(counts.status,1,'a canceled response must not rearm polling');
 });
 console.log('PASS: switching sections aborts the in-flight status read');
}finally{await browser.close();}
