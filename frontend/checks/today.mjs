import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_TODAY_APP_URL||'http://127.0.0.1:5175/';
await mkdir('checks/artifacts',{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const checks=[],reference='2026-12-07T08:00:00+08:00';
const item=(id,kind='activity',extra={})=>({id,revision:1,updated_at:reference,kind,relevance:kind==='learning_task'?'action_required':'opportunity',title:'[合成] '+id,summary:'合成概览检查',category:kind==='activity'?'讲座':'任务',start_at:kind==='activity'?'2026-12-09T19:00:00+08:00':null,end_at:kind==='activity'?'2026-12-09T20:00:00+08:00':null,due_at:kind==='activity'?'2026-12-08T18:00:00+08:00':'2026-12-06T17:00:00+08:00',registration_deadline:kind==='activity'?'2026-12-08T18:00:00+08:00':null,venue:null,eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'needs_review',review_reasons:[],user_status:'undecided',source_ids:['s'],evidence:[],match_info:{time_conflict:'unknown',eligibility_status:'unknown',reasons:[]},...extra});
const entry=(id,extra={})=>({id,item_id:null,item_revision:null,title:'[合成] 已保存课程 '+id,entry_type:'course',start_at:'2026-12-09T18:30:00+08:00',end_at:'2026-12-09T20:30:00+08:00',status:'confirmed',review_reasons:[],updated_at:reference,...extra});
async function scenario(options,run){
 const state={mode:'fixture',reference,records:[item('lecture'),item('overdue','learning_task'),item('unknown','activity',{start_at:null,end_at:null,due_at:null})],entries:[entry('course')],schedule:'ready',timezone:'Asia/Shanghai',requests:[],...options};
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',error=>errors.push(error.message));
 if(state.clock)await page.clock.setFixedTime(new Date(state.clock));
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;state.requests.push({method:request.method(),path,query:url.search});
  let status=200,json;
  if(path==='/api/capabilities'){
   status=state.capFailure|| (state.legacy?404:200);
   json=status===200?{data_mode:state.mode,features:{items:'ready',schedule:state.schedule}}:{error:{message:'CAPABILITY_READ_FAILED'}};
  }else if(path==='/api/items'||path==='/api/events'){
   status=state.itemFailure||200;
   const q=url.searchParams.get('q')||'';
   json=status===200?{items:structuredClone(state.records.filter(item=>item.title.includes(q))),total:state.records.length,data_mode:state.listMode||state.mode,mode:state.listMode||state.mode,demo_reference_at:state.listReference}:{error:{message:'ITEM_READ_FAILED'}};
   if(state.delay)await new Promise(resolve=>setTimeout(resolve,state.delay));
  }else if(path.endsWith('/user-status')&&request.method()==='PATCH'){
   const id=decodeURIComponent(path.split('/').at(-2)),value=state.records.find(item=>item.id===id);
   if(state.patchDelay)await new Promise(resolve=>setTimeout(resolve,state.patchDelay));
   value.user_status=request.postDataJSON().user_status;json={...value};
  }else if(path.startsWith('/api/items/')||path.startsWith('/api/events/')){
   const id=decodeURIComponent(path.split('/').at(-1));json=state.records.find(item=>item.id===id);if(!json){status=404;json={error:{message:'NOT_FOUND'}};}
  }else if(path==='/api/sources/s')json={source_id:'s',subject:'合成原文',body_text:'合成完整正文。',sent_at:null};
  else if(path==='/api/sync/status'){
   status=state.syncFailure||200;json=status===200?{status:'idle',mode:state.syncMode||state.mode,last_success_at:null,demo_reference_at:state.mode==='fixture'?state.reference:null,error:null}:{error:{message:'SYNC_READ_FAILED'}};
  }else if(path==='/api/schedule'){
   status=state.scheduleFailure||200;json=status===200?{items:state.entries}:{error:{message:'SCHEDULE_READ_FAILED'}};
  }else if(path==='/api/preferences'){
   status=state.preferenceFailure||200;json=status===200?{interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:false,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:state.timezone}:{error:{message:'PREFERENCE_READ_FAILED'}};
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json}).catch(()=>{});
 });
 try{
  await page.goto(base+'#today',{waitUntil:'networkidle'});
  await page.waitForFunction(()=>document.querySelector('[data-today-refresh]')?.disabled===false);
  await run(page,state);assert.deepEqual(errors,[]);
  assert.ok(state.requests.every(request=>request.method==='GET'||state.allowStatusWrite&&request.method==='PATCH'&&request.path.endsWith('/user-status')),'Only an explicitly tested inbox status change may write; Today stays read-only');
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
try{
 await scenario({},async page=>{
  assert.match(await page.locator('.today-welcome').innerText(),/合成参照日/);
  assert.equal(await page.locator('.mini-week .current').getAttribute('data-today-day'),'2026-12-07');
  assert.match(await page.locator('.timeline-row').first().innerText(),/overdue.*提交截止已过/s);
  assert.equal(await page.locator('[data-today-row="deadline:lecture"]').count(),1);
  assert.equal(await page.locator('[data-today-row="item:lecture"]').count(),1);
  assert.match(await page.locator('.week-focus').innerText(),/1 处明确时间重叠/);
  assert.match(await page.locator('.upcoming').innerText(),/缺少明确时间/);
  assert.equal(await page.locator('.discovery-card').count(),2);
 });checks.push('Approved Today sections show server items, separate deadlines/starts, saved courses, fixed reference and explicit overlaps');
 await scenario({records:[item('x','activity',{user_status:'completed'}),item('y','activity',{user_status:'ignored'}),item('z','activity',{lifecycle_status:'cancelled'}),item('accepted','activity',{user_status:'ignored'})],entries:[entry('accepted',{entry_type:'accepted_item',item_id:'accepted',item_revision:1,title:'[合成] 已确认且仍保留的安排'})]},async page=>{
  assert.equal(await page.locator('.timeline-row').count(),1);
  assert.match(await page.locator('.timeline-row').innerText(),/已确认且仍保留/);
  assert.equal(await page.locator('.discovery-card').count(),0);
 });checks.push('Completed/ignored/cancelled items do not create pending rows, while a saved schedule is retained independently');
 await scenario({entries:[entry('maybe',{status:'tentative'})]},async page=>{
  assert.match(await page.locator('[data-today-row="schedule:maybe"]').innerText(),/暂定安排/);
  assert.equal((await page.locator('.week-focus').innerText()).includes('明确时间重叠'),false);
  assert.match(await page.locator('.week-focus').innerText(),/未必覆盖全部/);
 });checks.push('Tentative schedules cannot establish a confirmed conflict or complete time coverage');
 await scenario({schedule:'not_implemented'},async(page,state)=>{
  assert.match(await page.locator('.today-warnings').innerText(),/个人时间功能尚未就绪/);
  assert.equal(await page.locator('[data-today-row^="schedule:"]').count(),0);
  assert.equal(state.requests.some(request=>['/api/schedule','/api/preferences'].includes(request.path)),false);
 });checks.push('Unimplemented schedule capability skips personal reads and never invents sample courses');
 await scenario({legacy:true,records:[item('lecture')]},async(page,state)=>{
  assert.equal(await page.locator('[data-today-row="deadline:lecture"]').count(),1);
  assert.match(await page.locator('.today-warnings').innerText(),/旧活动兼容视图/);
  assert.equal(state.requests.some(request=>request.path==='/api/schedule'),false);
 });checks.push('Legacy events preserve registration deadlines and explicit lack of personal-time coverage');
 await scenario({scheduleFailure:503},async(page,state)=>{
  assert.match(await page.locator('.today-warnings').innerText(),/SCHEDULE_READ_FAILED/);
  assert.equal(await page.locator('[data-today-row^="schedule:"]').count(),0);
  assert.equal(await page.locator('[data-today-row="item:lecture"]').count(),1);
  state.scheduleFailure=null;await page.locator('[data-today-refresh]').click();await page.waitForSelector('[data-today-row="schedule:course"]');
 });checks.push('Schedule failure leaves valid items visible and recovers with explicit GET refresh');
 await scenario({},async(page,state)=>{
  assert.equal(await page.locator('[data-today-row="schedule:course"]').count(),1);state.scheduleFailure=503;
  await page.locator('[data-today-refresh]').click();await page.waitForSelector('.today-warnings');
  assert.equal(await page.locator('[data-today-row^="schedule:"]').count(),0);
 });checks.push('Failed refresh cannot leave old courses or conflict claims displayed as current');
 await scenario({itemFailure:503},async page=>{
  assert.match(await page.locator('.today-warnings').innerText(),/ITEM_READ_FAILED/);
  assert.equal(await page.locator('[data-today-row="schedule:course"]').count(),1);
  assert.equal(await page.locator('.discovery-card').count(),0);
 });checks.push('Item failure remains visible while valid schedules are preserved, without fixture content fallback');
 await scenario({preferenceFailure:503},async page=>{
  assert.match(await page.locator('.today-warnings').innerText(),/暂按Asia\/Shanghai/);
  assert.equal(await page.locator('[data-today-row="schedule:course"]').count(),1);
 });checks.push('Preference failure explicitly discloses the fallback display timezone');
 for(const options of [{reference:null},{listMode:'real'},{listReference:'2026-12-08T08:00:00+08:00'},{syncFailure:503}])await scenario(options,async page=>{
  assert.equal(await page.locator('.today-welcome').count(),0);
  assert.equal(await page.locator('.timeline-row').count(),0);
  assert.equal(await page.locator('.api-today [role=alert]').count(),1);
 });checks.push('Missing fixture reference, conflicting modes/references and unavailable reference status never become real today');
 await scenario({legacy:true,records:[item('lecture')],syncFailure:503,listReference:reference},async page=>{
  assert.equal(await page.locator('.today-welcome').count(),1);assert.match(await page.locator('.today-warnings').innerText(),/SYNC_READ_FAILED/);
 });checks.push('An explicit legacy list reference permits a disclosed partial overview when sync status fails');
 await scenario({capFailure:503},async(page,state)=>{
  assert.match(await page.locator('.api-today [role=alert]').innerText(),/CAPABILITY_READ_FAILED/);
  state.capFailure=null;await page.locator('.api-today .empty [data-today-refresh]').click();await page.waitForSelector('.today-welcome');
 });checks.push('Capability errors are recoverable and never masked by sample data');
 await scenario({records:[],entries:[]},async page=>{
  assert.match(await page.locator('.upcoming').innerText(),/不表示课表完整或没有待办/);
  assert.match(await page.locator('.week-focus').innerText(),/未必覆盖全部/);
 });checks.push('An empty read is distinct from a claim that the user is free or has no obligations');
 await scenario({mode:'real',clock:'2026-12-31T23:30:00Z',records:[],entries:[]},async page=>{
  assert.equal(await page.locator('.mini-week .current').getAttribute('data-today-day'),'2027-01-01');
  assert.equal(await page.locator('[data-today-day="2027-01-03"]').count(),1);
  assert.match(await page.locator('.today-welcome').innerText(),/1月1日/);
 });checks.push('Real-mode date and year-crossing week follow the saved IANA timezone');
 await scenario({},async(page,state)=>{
  await page.locator('[data-page=inbox]').click();await page.waitForSelector('#inbox-search');
  await page.locator('#inbox-search').fill('不存在的搜索');await page.waitForTimeout(500);
  await page.locator('[data-page=today]').click();await page.waitForSelector('.discovery-card');
  await page.locator('.discovery-card[data-today-item=lecture]').focus();await page.keyboard.press('Enter');
  await page.waitForSelector('.detail h2');assert.match(await page.locator('.detail h2').innerText(),/lecture/);
  assert.equal(await page.locator('#inbox-search').inputValue(),'');
  assert.ok(state.requests.some(request=>request.path==='/api/items'&&!request.query.includes('q=')));
 });checks.push('Today reads all items independently of inbox search, and keyboard item links reset filters before opening exact detail');
 await scenario({},async(page,state)=>{
  state.delay=600;await page.locator('[data-today-refresh]').click();await page.locator('[data-page=inbox]').click();
  await page.waitForSelector('.reader');await page.waitForTimeout(750);assert.equal(await page.locator('.api-today').count(),0);
 });checks.push('Leaving Today aborts waiting; late overview responses cannot overwrite the inbox');
 for(const delay of [50,600])await scenario({allowStatusWrite:true,patchDelay:300},async(page,state)=>{
  await page.locator('[data-page=inbox]').click();await page.waitForSelector('#user-status:enabled');
  await page.locator('#user-status').selectOption('completed');state.delay=delay;
  await page.locator('[data-page=today]').click();await page.waitForSelector('.today-welcome');await page.waitForTimeout(400);
  assert.equal(await page.locator('[data-today-row="item:lecture"],[data-today-row="deadline:lecture"]').count(),0);
  assert.equal(await page.locator('.discovery-card[data-today-item=lecture]').count(),0);
  assert.equal(state.requests.filter(request=>request.method==='PATCH').length,1);
 });checks.push('A status save finishing before or after Today reads removes completed items without stale GET rollback');
 await scenario({records:[item('html','activity',{title:'<img src=x onerror="window.bad=1">'})]},async page=>{
  assert.equal(await page.locator('.api-today img[onerror]').count(),0);assert.equal(await page.evaluate(()=>window.bad),undefined);
  assert.match(await page.locator('.timeline-row').first().innerText(),/<img/);
 });checks.push('Server titles render as text without executing HTML');
 await scenario({},async page=>{
  const result=await page.evaluate(async()=>{
   const {buildToday}=await import('/src/today.ts');
   const event={id:'a',title:'A',rawKind:'activity',lifecycle:'active',userStatus:'undecided',start:'2026-12-07T09:00:00+08:00',end:'2026-12-07T10:00:00+08:00',dueAt:null};
   const e=(id,start,end)=>({id,title:id,entry_type:'personal',status:'confirmed',item_id:null,start_at:start,end_at:end});
   const touching=buildToday([event],[e('b','2026-12-07T10:00:00+08:00','2026-12-07T11:00:00+08:00')],'2026-12-07T08:00:00+08:00','Asia/Shanghai');
   const overnight=buildToday([],[e('night','2026-12-06T23:00:00+08:00','2026-12-07T01:00:00+08:00')],'2026-12-07T00:30:00+08:00','Asia/Shanghai');
   const dst=buildToday([],[e('fold','2026-11-01T01:15:00-04:00','2026-11-01T01:45:00-05:00')],'2026-11-01T01:30:00-04:00','America/New_York');
   const invalid=buildToday([{...event,start:null,end:null}],[],'2026-12-07T08:00:00+08:00','Asia/Shanghai');
   return {conflicts:touching.conflicts.length,night:overnight.rows[0].ongoing,occupied:overnight.occupied[0],fold:dst.rows[0].ongoing,foldDay:dst.today,unknown:invalid.unknown.length,invalidRows:invalid.rows.length};
  });
  assert.deepEqual(result,{conflicts:0,night:true,occupied:true,fold:true,foldDay:'2026-11-01',unknown:1,invalidRows:0});
 });checks.push('Half-open intervals, overnight ongoing schedules, DST fold and unknown-time rows are conservative');
 await scenario({},async page=>{
  for(const theme of ['dark','light']){await page.locator(`[data-theme-choice=${theme}]`).click();await page.waitForTimeout(350);await page.screenshot({path:`checks/artifacts/today-${theme}-desktop.png`,fullPage:true});}
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:'checks/artifacts/today-light-mobile.png',fullPage:true});
 });checks.push('Dynamic content keeps the approved layout/themes usable at 390px without overflow');
 await writeFile('checks/artifacts/today-results.json',JSON.stringify({result:'passed',groups:checks.length,checks,scope:'Controlled synthetic responses only; no real sources, model or writes'},null,2));
 console.log(JSON.stringify({result:'passed',groups:checks.length,checks},null,2));
}finally{await browser.close();}
