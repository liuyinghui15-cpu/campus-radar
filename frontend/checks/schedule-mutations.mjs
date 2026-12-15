import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir,writeFile } from 'node:fs/promises';
const base=process.env.BAYMUSE_SCHEDULE_APP_URL||'http://127.0.0.1:5183/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[],at='2026-12-01T10:00:00+08:00';
const item={id:'a1',revision:1,updated_at:at,kind:'activity',relevance:'opportunity',title:'[合成] 讲座',summary:'',category:'讲座',start_at:'2026-12-02T19:00:00+08:00',end_at:'2026-12-02T20:00:00+08:00',due_at:null,venue:null,eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'ready',review_reasons:[],source_ids:['s1'],evidence:[],match_info:{}};
const entry={id:'sch1',item_id:'a1',item_revision:1,entry_type:'accepted_item',title:'[合成] 原安排',start_at:item.start_at,end_at:item.end_at,status:'confirmed',review_reasons:[],updated_at:at};
const reminder={id:'r1',item_id:'a1',schedule_id:'sch1',item_revision:1,channel:'in_app',due_at:at,status:'pending',delivery_status:'unknown',last_error:null};
const prefs={interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:false,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:'Asia/Shanghai'};
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const s={item:structuredClone(item),entries:[structuredClone(entry)],reminders:[structuredClone(reminder)],writes:[],requests:[],...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname,method=req.method();s.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities')json={data_mode:'fixture',features:{items:'ready',schedule:'ready',notifications:s.capability||'ready'}};
  else if(path==='/api/sync/status'){s.syncReads=(s.syncReads||0)+1;json={status:'idle',mode:s.syncReads>1?(s.mode||'fixture'):'fixture',last_success_at:null,demo_reference_at:s.noReference&&s.syncReads>1?null:'2026-12-01T00:00:00+08:00',error:null};}
  else if(path==='/api/items')json={items:[item],data_mode:'fixture'};
  else if(path==='/api/items/a1'){status=s.itemFailure||200;json=s.item;}
  else if(path==='/api/preferences')json=prefs;
  else if(path==='/api/schedule')json={items:structuredClone(s.entries.filter(e=>e.status!=='cancelled'))};
  else if(path==='/api/reminders'){status=s.reminderFailure||200;json={items:structuredClone(s.reminders)};}
  else if(path==='/api/schedule/sch1'&&['PATCH','DELETE'].includes(method)){
   const value=method==='PATCH'?req.postDataJSON():null;s.writes.push({method,value});status=s.failure|| (method==='DELETE'?204:200);
   if(!s.failure||s.persist){
    const found=s.entries[0];
    if(method==='PATCH'){
     const moved=Date.parse(value.start_at)!==Date.parse(found.start_at)||Date.parse(value.end_at)!==Date.parse(found.end_at);
     Object.assign(found,value,{updated_at:'2026-12-01T11:00:00+08:00'});
     if(moved&&!s.keepReminders)s.reminders.forEach(r=>{if(['pending','failed'].includes(r.status))r.status='cancelled';});
    }else{found.status='cancelled';if(!s.keepReminders)s.reminders.forEach(r=>{if(['pending','failed'].includes(r.status))r.status='cancelled';});}
   }
   json=status<300?(s.badPayload||structuredClone(s.entries[0])):{error:{message:'SYNTHETIC_WRITE_FAILURE'}};
   if(s.writeDelay)await new Promise(resolve=>setTimeout(resolve,s.writeDelay));
   if(s.abortWrite){await route.abort();return;}
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  if(status===204)await route.fulfill({status});else await route.fulfill({status,json});
 });
 try{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.locator('[data-pt-action=entry]').first().click();
  await page.waitForFunction(()=>document.querySelector('[data-schedule-review=edit]')||document.querySelector('#plan-content [role=alert]'));
  await run(page,s);assert.deepEqual(errors,[]);
  assert.ok(s.requests.every(r=>r.startsWith('GET ')||['PATCH /api/schedule/sch1','DELETE /api/schedule/sch1'].includes(r)));
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
async function preview(page,{title='[合成] 新安排',start='2026-12-03T19:00:00',end='2026-12-03T20:00:00'}={}){
 await page.locator('[data-schedule-review=edit]').click();
 await page.locator('#schedule-review-form [name=title]').fill(title);
 await page.locator('#schedule-review-form [name=start]').fill(start);await page.locator('#schedule-review-form [name=end]').fill(end);
 await page.locator('#schedule-review-form button[type=submit]').click();await page.waitForSelector('.schedule-change-preview');
}
async function confirm(page,action='save'){
 await page.locator('[data-schedule-ack]').check();await page.locator(`[data-schedule-review=${action}]`).click();
}
const idle=page=>page.waitForFunction(()=>document.querySelector('[data-schedule-review=refresh]')?.disabled===false||document.querySelector('.schedule-write-success'));
try{
 await mkdir('checks/artifacts',{recursive:true});
 await scenario({},async(page,s)=>{
  await preview(page);assert.equal(s.writes.length,0);assert.equal(await page.locator('[data-schedule-review=save]').isDisabled(),true);
  await confirm(page);await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
  assert.deepEqual(Object.keys(s.writes[0].value).sort(),['end_at','item_revision','start_at','title']);
  assert.equal(s.reminders[0].status,'cancelled');await page.locator('[data-schedule-review=done]').click();
  await page.waitForSelector('[data-pt-action=entry]');assert.match(await page.locator('.calendar-layout').innerText(),/新安排/);
 });results.push('Explicit preview and acknowledgement precede one PATCH, reminder retirement is checked, and calendar refreshes');
 await scenario({entries:[{...entry,entry_type:'personal',item_id:null,item_revision:null}]},async(page,s)=>{
  await preview(page);await confirm(page);await page.waitForSelector('.schedule-write-success');assert.equal('item_revision' in s.writes[0].value,false);
 });results.push('Manual time edits omit item revision and preserve entry type');
 await scenario({entries:[{...entry,entry_type:'course',item_id:null,item_revision:null}]},async(page,s)=>{
  await page.locator('[data-schedule-review=cancel]').click();assert.equal(s.writes.length,0);assert.equal(await page.locator('[data-schedule-review=remove]').isDisabled(),true);
  await confirm(page,'remove');await page.waitForSelector('.schedule-write-success');assert.deepEqual(s.writes,[{method:'DELETE',value:null}]);
  assert.equal(s.reminders[0].status,'cancelled');await page.locator('[data-schedule-review=done]').click();assert.equal(await page.locator('[data-pt-action=entry]').count(),0);
 });results.push('Course cancellation handles an empty 204, confirms active-list removal and keeps original item intact');
 await scenario({entries:[{...entry,start_at:'2026-12-02T19:00:17+08:00',end_at:'2026-12-02T20:00:33+08:00'}]},async(page,s)=>{
  await page.locator('[data-schedule-review=edit]').click();assert.match(await page.locator('[name=start]').inputValue(),/:17$/);
  await page.locator('[name=title]').fill('只改名称');await page.locator('#schedule-review-form button[type=submit]').click();await confirm(page);await page.waitForSelector('.schedule-write-success');
  assert.equal(s.reminders[0].status,'pending');assert.match(s.writes[0].value.end_at,/:33\+08:00$/);
 });results.push('Title-only edits preserve seconds and pending reminders');
 await scenario({},async(page,s)=>{
  await preview(page,{start:'2026-12-02T11:00',end:'2026-12-02T12:00'});
  await page.locator('[name=offset]').fill('+00:00');assert.equal(await page.locator('.schedule-change-preview').count(),0);
  await page.locator('[name=endOffset]').fill('+00:00');await page.locator('#schedule-review-form button[type=submit]').click();
  assert.match(await page.locator('.schedule-change-preview').innerText(),/起止时刻相同/);await confirm(page);await page.waitForSelector('.schedule-write-success');assert.equal(s.reminders[0].status,'pending');
 });results.push('Editing a draft invalidates prior confirmation; equivalent offsets do not retire reminders');
 for(const extra of [{item:{...item,revision:2}},{item:{...item,revision:0}},{itemFailure:503},{item:{...item,change_info:{change_type:'cancellation',related_item_ids:['a1'],reasons:['待核查']}}}])await scenario(extra,async(page,s)=>{
  await page.locator('[data-schedule-review=edit]').click();await page.locator('#schedule-review-form button[type=submit]').click();
  assert.equal(await page.locator('[data-schedule-review=save]:enabled').count(),0);assert.equal(s.writes.length,0);
 });results.push('Pending revisions, invalid/missing item data and change candidates cannot be accepted through schedule editing');
 for(const extra of [{reminderFailure:503},{reminders:[{...reminder,status:'processing'}]},{reminders:[{...reminder,status:'unknown'}]},{capability:'not_implemented'}])await scenario(extra,async(page,s)=>{
  await preview(page);assert.equal(await page.locator('[data-schedule-review=save]').isDisabled(),true);
  await page.locator('[data-schedule-review=cancel]').click();assert.equal(await page.locator('[data-schedule-review=remove]').isDisabled(),true);assert.equal(s.writes.length,0);
 });results.push('Reminder read failures, processing/unknown states and unavailable capability close both write paths');
 await scenario({},async(page,s)=>{
  await preview(page);s.entries[0].title='另一窗口已修改';await confirm(page);await idle(page);
  assert.match(await page.locator('#plan-content [role=alert]').innerText(),/没有提交/);assert.equal(s.writes.length,0);
 });results.push('Preflight rereads reject a changed schedule snapshot before writing');
 await scenario({failure:409},async(page,s)=>{
  await preview(page);await confirm(page);await idle(page);assert.match(await page.locator('[role=alert]').innerText(),/409/);
  assert.equal(await page.locator('[data-schedule-review=save]').isDisabled(),true);await page.locator('[data-schedule-review=refresh]').click();await page.waitForSelector('[data-schedule-review=edit]');assert.equal(s.writes.length,1);
 });results.push('409 locks stale preview until a fresh read and a new explicit confirmation');
 await scenario({failure:422},async(page,s)=>{
  await preview(page);await confirm(page);await idle(page);assert.match(await page.locator('[role=alert]').innerText(),/SYNTHETIC_WRITE_FAILURE/);
  assert.equal(await page.locator('[data-schedule-ack]').isChecked(),false);s.failure=null;await confirm(page);await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,2);
 });results.push('A definite validation rejection keeps the draft and requires explicit acknowledgement to retry');
 for(const extra of [{failure:503,persist:true},{abortWrite:true},{badPayload:{...entry,id:'foreign'}}])await scenario(extra,async(page,s)=>{
  await preview(page);await confirm(page);await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
 });results.push('Persisted 5xx, dropped responses and wrong response identities are verified by GET without repeating PATCH');
 await scenario({failure:503},async(page,s)=>{
  await preview(page);await confirm(page);await idle(page);assert.match(await page.locator('[role=alert]').innerText(),/仍待核查/);
  assert.equal(await page.locator('[data-schedule-review=save]').isDisabled(),true);
  await page.keyboard.press('Escape');await page.locator('[data-pt-action=entry]').first().click();await idle(page);
  assert.equal(await page.locator('[data-schedule-review=edit]').isDisabled(),true);
  s.entries[0]={...s.entries[0],...s.writes[0].value};s.reminders[0].status='cancelled';
  await page.locator('[data-schedule-review=refresh]').click();await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
 });results.push('Uncertain writes stay locked across dialog close/reopen; only GET reconciliation clears them');
 await scenario({keepReminders:true},async(page,s)=>{
  await preview(page);await confirm(page);await idle(page);assert.equal(await page.locator('.schedule-write-success').count(),0);
  assert.match(await page.locator('[role=alert]').innerText(),/仍待核查/);assert.equal(s.writes.length,1);
 });results.push('A saved time with still-pending old reminders never reports the combined operation as verified');
 await scenario({failure:503,persist:true},async(page,s)=>{
  await page.locator('[data-schedule-review=cancel]').click();await confirm(page,'remove');await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
 });results.push('Lost cancellation response is checked through active-list absence and retired reminders, with no second DELETE');
 await scenario({writeDelay:500},async(page,s)=>{
  await preview(page);await page.locator('[data-schedule-ack]').check();await page.locator('[data-schedule-review=save]').click();
  await page.keyboard.press('Escape');assert.equal(await page.locator('#plan-dialog').evaluate(n=>n.open),true);
  assert.equal(await page.locator('[data-close=plan]').isDisabled(),true);await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
 });results.push('Busy confirmation disables duplicate actions and prevents Escape/close from detaching the pending write');
 for(const extra of [{mode:'real'},{noReference:true}])await scenario(extra,async(page,s)=>{assert.match(await page.locator('#plan-content [role=alert]').innerText(),/数据模式|参照时间/);assert.equal(s.writes.length,0);});results.push('Mode mismatch and missing fixture reference fail closed before edit/cancel');
 await scenario({},async(page,s)=>{
  await preview(page,{title:'<img src=x onerror=window.bad=1>'});assert.equal(await page.locator('.schedule-change-preview img').count(),0);
  await page.setViewportSize({width:390,height:844});
  for(const theme of ['dark','light']){await page.locator(`[data-theme-choice=${theme}]`).evaluate(n=>n.click());assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.screenshot({path:`checks/artifacts/schedule-write-${theme}-mobile.png`,fullPage:true});}
  await page.locator('[data-schedule-ack]').focus();await page.keyboard.press('Space');await page.locator('[data-schedule-review=save]').focus();await page.keyboard.press('Enter');await page.waitForSelector('.schedule-write-success');assert.equal(s.writes.length,1);
 });results.push('Untrusted titles remain text; 390px layout, both themes and keyboard confirmation work');
 await writeFile('checks/artifacts/schedule-mutations-results.json',JSON.stringify({passed:true,groups:results.length,results,scope:'Controlled synthetic API; only explicit schedule PATCH/DELETE'},null,2));console.log(JSON.stringify({passed:true,groups:results.length,results},null,2));
}finally{await browser.close();}
