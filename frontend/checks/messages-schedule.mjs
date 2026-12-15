import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir,writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_MESSAGES_APP_URL||'http://127.0.0.1:5183/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[],at='2026-12-01T10:00:00+08:00';
const note=(id='n1',extra={})=>({id,kind:'reminder',item_id:'a1',title:'[合成] 讲座提醒',body:'打开原文核查时间。',created_at:at,read_at:null,...extra});
const reminder=(id='r1',extra={})=>({id,item_id:'a1',schedule_id:null,item_revision:1,channel:'in_app',due_at:'2026-12-02T18:00:00+08:00',status:'pending',delivery_status:'unknown',last_error:null,...extra});
const item={id:'a1',revision:2,updated_at:at,kind:'activity',relevance:'opportunity',title:'[合成] 当前讲座',summary:'可核查活动',category:'讲座',start_at:'2026-12-02T19:00:00+08:00',end_at:'2026-12-02T20:00:00+08:00',due_at:null,venue:null,eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'ready',review_reasons:[],source_ids:['s1'],evidence:[],match_info:{time_conflict:'unknown',eligibility_status:'unknown',reasons:[]}};
const entry={id:'sch1',item_id:'a1',item_revision:1,entry_type:'accepted_item',title:'[合成] 原安排',start_at:item.start_at,end_at:item.end_at,status:'confirmed',review_reasons:[],updated_at:at};
const prefs={interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:false,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:'Asia/Shanghai'};

async function scenario(options,run,route='#settings/notifications'){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const state={mode:'fixture',syncMode:'fixture',notifications:'ready',notes:[note()],reminders:[reminder()],entries:[entry],requests:[],...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();state.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities')json={data_mode:state.mode,features:{items:'ready',schedule:'ready',notifications:state.notifications}};
  else if(path==='/api/sync/status')json={status:'idle',mode:state.syncMode,last_success_at:null,demo_reference_at:'2026-12-01T00:00:00+08:00',error:null};
  else if(path==='/api/items')json={items:[state.item||item],data_mode:state.mode};
  else if(path==='/api/items/a1'){status=state.itemFailure||200;json=status===200?(state.item||item):{error:{message:'ITEM_FAILURE'}};}
  else if(path==='/api/sources/s1')json={source_id:'s1',subject:'[合成] 原文',body_text:'完整合成通知。',sent_at:at};
  else if(path==='/api/preferences')json=prefs;
  else if(path==='/api/schedule')json={items:state.entries};
  else if(path==='/api/schedule/sch1'&&method==='PATCH'){const payload=JSON.parse(request.postData()||'{}'),old=state.entries.find(value=>value.id==='sch1'),updated={...old,...payload,updated_at:at},acceptsRevision=Number.isSafeInteger(payload.item_revision)&&payload.item_revision!==old.item_revision;if(state.persistSchedule!==false)state.entries=state.entries.map(value=>value.id==='sch1'?updated:value);if(acceptsRevision&&(state.persistSchedule!==false||state.cancelRemindersOnPatch))state.reminders=state.reminders.map(value=>value.schedule_id==='sch1'&&value.item_id===old.item_id&&value.item_revision===old.item_revision&&['pending','failed'].includes(value.status)?{...value,status:'cancelled'}:value);json=updated;}
  else if(path==='/api/notifications'){
   status=state.notesFailure||200;json=status===200?(state.notesPayload||{items:structuredClone(state.notes),total:state.notes.length}):{error:{message:'NOTES_FAILURE'}};
   if(state.notesDelay)await new Promise(resolve=>setTimeout(resolve,state.notesDelay));
  }else if(path==='/api/reminders'){
   status=state.remindersFailure||200;
   const scheduleId=new URL(request.url()).searchParams.get('schedule_id');
   json=status===200?{items:state.reminders.filter(value=>!scheduleId||value.schedule_id===scheduleId)}:{error:{message:'REMINDERS_FAILURE'}};
  }else if(path.startsWith('/api/notifications/')&&method==='PATCH'){
   const id=decodeURIComponent(path.split('/').at(-2)),found=state.notes.find(value=>value.id===id);
   status=state.markFailure||200;
   if(found&&(status===200||state.persistOnFailure))found.read_at=at;
   json=status===200?(state.markPayload||found):{error:{message:'READ_FAILURE'}};
   if(state.markDelay)await new Promise(resolve=>setTimeout(resolve,state.markDelay));
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json}).catch(()=>{});
 });
 try{
  await page.goto(base+route,{waitUntil:'networkidle'});
  if(route.startsWith('#settings'))await page.waitForFunction(()=>document.querySelector('[data-messages-refresh]')?.disabled===false);
  else if(route.startsWith('#calendar'))await page.waitForSelector('.calendar-layout');
  else await page.waitForSelector('.detail h2');
  await run(page,state);
  assert.deepEqual(errors,[]);
  assert.ok(state.requests.every(request=>request.startsWith('GET ')||/^PATCH \/api\/notifications\/[^/]+\/read$/.test(request)||/^PATCH \/api\/schedule\/[^/]+$/.test(request)),'Only explicitly marking read can write');
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
const row=page=>page.locator('[data-notification-id=n1]');
const idle=page=>page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]')||document.querySelector('[data-message-read=n1]').disabled===false);
try{
 await scenario({notes:[note(),note('n2',{item_id:null,read_at:at})],reminders:[reminder('r1',{status:'submitted',channel:'email',delivery_status:'delivered'}),reminder('r2',{status:'submitted',delivery_status:'delivered'}),reminder('r3',{channel:'new-channel',status:'new-status'})]},async(page,state)=>{
  assert.match(await page.locator('.message-center').innerText(),/合成演示数据/);
  assert.equal(await page.locator('.notification-row').count(),2);
  assert.match(await page.locator('[data-reminder-id=r1]').innerText(),/已提交.*送达情况未知/s);
  assert.match(await page.locator('[data-reminder-id=r2]').innerText(),/已写入消息中心/);
  assert.match(await page.locator('[data-reminder-id=r3]').innerText(),/未知渠道.*状态未知/s);
  assert.equal(state.requests.some(value=>value.startsWith('PATCH')),false);
  await page.locator('[data-messages-unread]').check();assert.equal(await page.locator('.notification-row').count(),1);
 });results.push('Fixture identity, unread filter and channel-specific delivery semantics stay explicit; opening never marks read');
 await scenario({notes:[note(),note('n2',{kind:'change'}),note('n3',{kind:'system'}),note('n4',{kind:'constructor'}),note('n5',{kind:'__proto__'})],reminders:[reminder('r1',{channel:'constructor',status:'__proto__'})]},async(page,state)=>{
  assert.deepEqual(await page.locator('.notification-kind').allTextContents(),['到点提醒','事项变更','系统消息','其他消息','其他消息']);
  assert.match(await page.locator('[data-reminder-id=r1]').innerText(),/未知渠道.*状态未知/s);
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.equal(state.requests.some(value=>!value.startsWith('GET ')),false);
 });results.push('Notification kinds stay distinct; unknown and prototype-like strings never impersonate supported types, channels or statuses');
 await scenario({},async(page,state)=>{
  await row(page).locator('[data-message-open]').click();await page.waitForSelector('.detail h2');
  assert.equal(await page.locator('.detail h2').innerText(),item.title);
  assert.equal(state.requests.some(value=>value.startsWith('PATCH')),false);
 });results.push('Notification links open the exact actual item and source reader without changing read status');
 await scenario({},async(page,state)=>{
  await page.locator('[data-messages-unread]').check();
  await page.locator('[data-message-read=n1]').click();
  await page.waitForFunction(()=>document.querySelectorAll('.notification-row').length===0);
  assert.equal(state.requests.filter(value=>value.startsWith('PATCH')).length,1);
  assert.equal(await page.locator('[data-messages-unread]').evaluate(node=>document.activeElement===node),true);
  await page.locator('[data-messages-unread]').uncheck();assert.match(await row(page).innerText(),/已读/);
 });results.push('Explicit mark-read persists before removing the unread row, with usable keyboard focus');
 await scenario({markFailure:422},async(page,state)=>{
  await page.locator('[data-message-read=n1]').click();await idle(page);
  assert.match(await row(page).innerText(),/未能标为已读.*READ_FAILURE/s);
  state.markFailure=null;await page.locator('[data-message-read=n1]').click();await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
  assert.equal(state.requests.filter(value=>value.startsWith('PATCH')).length,2);
 });results.push('A definite 4xx failure retains unread state and only an explicit retry writes again');
 await scenario({markFailure:503,persistOnFailure:true},async(page,state)=>{
  await page.locator('[data-message-read=n1]').click();await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
  assert.match(await row(page).innerText(),/已读/);
  assert.equal(state.requests.filter(value=>value.startsWith('PATCH')).length,1);
 });results.push('A lost/5xx mark result is reconciled with GET, without a repeated PATCH');
 await scenario({markFailure:503},async(page,state)=>{
  await page.locator('[data-message-read=n1]').click();await page.waitForSelector('.notification-row [role=alert]');
  assert.equal(await page.locator('[data-message-read=n1]').isDisabled(),true);
  state.notes[0].read_at=at;await page.locator('[data-message-check=n1]').click();await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
  assert.equal(state.requests.filter(value=>value.startsWith('PATCH')).length,1);
 });results.push('Uncertain unread remains locked until GET confirms it; verification never retries the write');
 await scenario({markPayload:note('foreign',{read_at:at}),markFailure:null},async(page,state)=>{
  state.persistOnFailure=false;
  // Route's success represents a persisted n1; the wrong response ID must trigger GET verification.
  const before=state.requests.filter(v=>v==='GET /api/notifications').length;
  await page.locator('[data-message-read=n1]').click();await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
  assert.ok(state.requests.filter(v=>v==='GET /api/notifications').length>before);
  assert.equal(await page.locator('[data-notification-id=foreign]').count(),0);
 });results.push('Wrong response identity is rejected and reconciled through the requested message ID');
 await scenario({markDelay:250},async(page,state)=>{
  state.notesPayload={items:[note()],total:1};state.notesDelay=650;
  await page.locator('[data-message-read=n1]').click();
  await page.locator('[data-messages-refresh]').click();
  await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
  await page.waitForFunction(()=>document.querySelector('[data-messages-refresh]')?.disabled===false);
  assert.equal(await page.locator('[data-message-read=n1]').count(),0,'Late unread snapshot cannot roll a successful receipt back');
  assert.equal(state.requests.filter(value=>value.startsWith('PATCH')).length,1);
 });results.push('Concurrent refresh and mark-read cannot roll a confirmed receipt back to unread');
 for(const [failure,other] of [['notesFailure','.reminder-row'],['remindersFailure','.notification-row']])await scenario({[failure]:503},async page=>{
  assert.equal(await page.locator(other).count(),1);assert.match(await page.locator('.message-center [role=alert]').innerText(),/FAILURE/);
 });results.push('Notifications and reminder failures remain independent and do not fabricate empty success');
 await scenario({notifications:'not_implemented'},async(page,state)=>{
  assert.match(await page.locator('.message-center').innerText(),/尚未开放消息中心/);
  assert.equal(state.requests.includes('GET /api/notifications'),false);
  assert.equal(state.requests.includes('GET /api/reminders'),false);
 });results.push('Unavailable notification capability prevents new reads and all writes');
 await scenario({syncMode:'real'},async(page,state)=>{
  assert.match(await page.locator('.message-center [role=alert]').innerText(),/数据模式不一致/);
  assert.equal(state.requests.includes('GET /api/notifications'),false);
 });results.push('Mode mismatch fails closed before displaying notification contents');
 for(const notesPayload of [{items:[note(),note()],total:2},{items:[note('n1',{read_at:'yesterday'})],total:1},{items:[note('n1',{item_id:[]})],total:1}])await scenario({notesPayload},async page=>{
  assert.equal(await page.locator('.notification-row').count(),0);assert.match(await page.locator('.message-center [role=alert]').innerText(),/通知/);
 });results.push('Duplicate notification IDs, malformed read timestamps and item IDs fail visibly');
 await scenario({notes:[note('n1',{title:'<img src=x onerror="window.bad=1">',body:'<script>window.bad=1</script>\n'+'长内容'.repeat(100)})]},async page=>{
  assert.equal(await page.locator('.message-center img,.message-center script').count(),0);
  assert.equal(await page.evaluate(()=>window.bad),undefined);
  for(const theme of ['dark','light']){await page.locator(`[data-theme-choice=${theme}]`).click();await page.waitForTimeout(300);await page.screenshot({path:`checks/artifacts/messages-${theme}.png`,fullPage:true});}
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.locator('[data-message-read=n1]').focus();await page.keyboard.press('Enter');await page.waitForFunction(()=>!document.querySelector('[data-message-read=n1]'));
 });results.push('Long untrusted text stays plain, both themes and 390px keyboard actions remain usable');
 await scenario({notesDelay:400},async(page,state)=>{
  await page.locator('[data-messages-refresh]').click();
  await page.locator('a[href="#settings/appearance"]').click();await page.waitForTimeout(550);
  assert.equal(await page.locator('.message-center').count(),0);
  assert.match(await page.locator('.settings-section').innerText(),/外观与体验/);
 });results.push('Late notification reads never overwrite another settings page');
 await scenario({reminders:[reminder('r1',{schedule_id:'sch1'})]},async(page,state)=>{
  await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');
  assert.match(await page.locator('#plan-content').innerText(),/原确认版本 1；当前事项版本 2/);
  assert.match(await page.locator('.schedule-update-notice').innerText(),/发现待确认的事项更新.*当前日程仍绑定原确认版本/s);
  assert.match(await page.locator('#plan-content').innerText(),/站内消息/);
  await page.locator('[data-schedule-review=edit]').click();await page.locator('#schedule-review-form [name=start]').fill('2026-12-03T19:00');await page.locator('#schedule-review-form [name=end]').fill('2026-12-03T20:00');
  await page.locator('#schedule-review-form button[type=submit]').click();
  assert.match(await page.locator('.schedule-change-preview').innerText(),/时间发生变化/);
  assert.equal(await page.locator('.schedule-change-preview .primary').isDisabled(),true);
  await page.locator('[data-schedule-review=cancel]').click();assert.match(await page.locator('.schedule-change-preview').innerText(),/没有取消安排或提醒/);
  assert.equal(state.requests.some(value=>value.startsWith('PATCH')||value.startsWith('DELETE')),false);
 },'#calendar');results.push('Current schedule, item revision and reminders can be reviewed; edit/cancel previews never write');
 for(const [revision,expected] of [[2,null],[3,/版本顺序异常/]]){
  await scenario({entries:[{...entry,item_revision:revision}]},async(page,state)=>{
   await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');
   if(expected){
    assert.match(await page.locator('.schedule-update-notice').innerText(),expected);
    await page.locator('[data-schedule-review=edit]').click();await page.locator('#schedule-review-form button[type=submit]').click();
    assert.equal(await page.locator('.schedule-change-preview [data-schedule-review=save]').isDisabled(),true);
   }
   else assert.equal(await page.locator('.schedule-update-notice').count(),0);
   assert.equal(state.requests.some(value=>!value.startsWith('GET ')),false);
  },'#calendar');
 }
 await scenario({reminders:[reminder('old-pending',{schedule_id:'sch1'}),reminder('old-failed',{schedule_id:'sch1',status:'failed'})]},async(page,state)=>{
  await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');
  await page.locator('[data-schedule-review=edit]').click();assert.match(await page.locator('.schedule-update-notice').innerText(),/本次保存将接受最新事项版本.*旧版本待处理或失败的提醒/);
  await page.locator('#schedule-review-form button[type=submit]').click();
  assert.match(await page.locator('.schedule-change-preview label.pt-ack').innerText(),/接受最新事项版本.*旧版本待处理或失败的提醒/);
  assert.match(await page.locator('.schedule-change-preview .quiet-note').nth(1).innerText(),/接受最新事项版本.*作废.*旧版本待处理或失败的提醒/);
  const ack=page.locator('[data-schedule-ack]');await ack.check();await page.locator('[data-schedule-review=save]').click();await page.waitForSelector('.schedule-write-success');
  assert.equal(state.entries[0].item_revision,2);assert.deepEqual(state.reminders.map(value=>value.status),['cancelled','cancelled']);assert.ok(state.requests.includes('PATCH /api/schedule/sch1'));
 },'#calendar');results.push('Pending newer revision requires explicit preview; old pending/failed reminders are retired and verified');
 await scenario({persistSchedule:false,cancelRemindersOnPatch:true,reminders:[reminder('old-pending',{schedule_id:'sch1'}),reminder('old-failed',{schedule_id:'sch1',status:'failed'})]},async(page,state)=>{
  await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');await page.locator('[data-schedule-review=edit]').click();
  await page.locator('#schedule-review-form button[type=submit]').click();await page.locator('[data-schedule-ack]').check();await page.locator('[data-schedule-review=save]').click();
  await page.waitForSelector('.pt-error[role=alert]');assert.equal(await page.locator('.schedule-write-success').count(),0);assert.equal(state.entries[0].item_revision,1);
  assert.deepEqual(state.reminders.map(value=>value.status),['cancelled','cancelled']);
 },'#calendar');results.push('Revision-only acceptance fails reconciliation when GET does not show the new item revision, even if old reminders retired');
 await scenario({itemFailure:503},async(page,state)=>{
  await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');
  assert.match(await page.locator('.schedule-update-notice').innerText(),/暂无法核实/);
  assert.match(await page.locator('#plan-content').innerText(),/ITEM_FAILURE/);
  assert.equal(state.requests.some(value=>!value.startsWith('GET ')),false);
 },'#calendar');results.push('Equal revisions avoid false update claims; reversed or unreadable current versions stay explicitly unverified without writes');
 await scenario({},async page=>{
  await page.locator('[data-pt-action=entry]').click();await page.waitForSelector('[data-schedule-review=edit]');await page.locator('[data-schedule-review=edit]').click();
  await page.locator('#schedule-review-form [name=end]').fill('2026-12-02T18:00');await page.locator('#schedule-review-form button[type=submit]').click();
  assert.match(await page.locator('#plan-content [role=alert]').innerText(),/结束时间必须晚于/);
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.keyboard.press('Escape');assert.equal(await page.locator('#plan-dialog').evaluate(node=>node.open),false);
 },'#calendar');results.push('Invalid schedule intervals are rejected without writes; preview closes from keyboard at 390px');
 for(const change_info of [{change_type:'update',related_item_ids:[],reasons:['[合成] 可能改期，请核对场次']},{change_type:'cancellation',related_item_ids:['a-other'],reasons:['<script>window.bad=1</script>']},{change_type:'duplicate',related_item_ids:[],reasons:[]}]){
  await scenario({item:{...item,change_info}},async(page,state)=>{
   await page.waitForSelector('.change-candidate');
   assert.match(await page.locator('.change-candidate').innerText(),/待确认信息.*不代表.*已经更新/s);
   assert.equal(await page.locator('[data-plan=a1]').isDisabled(),true);
   assert.equal(await page.locator('.change-candidate script').count(),0);
   assert.equal(state.requests.some(value=>value.startsWith('PATCH')||value.startsWith('POST')),false);
  },'#inbox/a1');
 }results.push('Update/cancellation candidates and invalid change fields remain review-only; no guessed association or schedule acceptance');
 await mkdir('checks/artifacts',{recursive:true});await writeFile('checks/artifacts/messages-schedule-results.json',JSON.stringify({passed:true,groups:results.length,results,scope:'Controlled synthetic responses; only explicit mark-read PATCH is allowed'},null,2));console.log(JSON.stringify({passed:true,groups:results.length,results},null,2));
}finally{await browser.close();}
