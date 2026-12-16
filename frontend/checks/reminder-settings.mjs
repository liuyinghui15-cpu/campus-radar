import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir,writeFile } from 'node:fs/promises';
const base=process.env.BAYMUSE_REMINDERS_APP_URL||'http://127.0.0.1:5184/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const at='2026-12-01T10:00:00+08:00',reference='2026-12-01T00:00:00+08:00',results=[];
const pushDevice={id:'sub_'+ '1'.repeat(20),status:'active',created_at:at,failure_count:0};
const item={id:'a1',revision:1,updated_at:at,kind:'learning_task',relevance:'action_required',title:'[合成] 项目提交',summary:'截止提醒不创建工作时段',category:'课程任务',start_at:null,end_at:null,due_at:'2026-12-11T17:00:00+08:00',venue:null,eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'ready',review_reasons:[],user_status:'pending',source_ids:['s1'],evidence:[],match_info:{}};
const entry={id:'sch1',item_id:'a1',item_revision:1,entry_type:'accepted_item',title:'[合成] 已确认安排',start_at:'2026-12-02T19:00:00+08:00',end_at:'2026-12-02T20:00:00+08:00',status:'confirmed',review_reasons:[],updated_at:at};
const reminder=(id='r1',extra={})=>({id,item_id:'a1',schedule_id:null,item_revision:1,channel:'in_app',due_at:item.due_at,status:'pending',delivery_status:'unknown',last_error:null,...extra});
const prefs={interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:true,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:'Asia/Shanghai'};
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const s={item:structuredClone(item),reminders:[],entries:[],writes:[],requests:[],...options};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();s.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities'){s.capsReads=(s.capsReads||0)+1;json={data_mode:'fixture',features:{items:'ready',schedule:'ready',notifications:s.capsReads>1?(s.notifications||'ready'):'ready',email_push:s.email||'not_implemented',web_push:'ready'}};}
  else if(path==='/api/sync/status'){s.syncReads=(s.syncReads||0)+1;json={status:'idle',mode:s.syncReads>1?(s.mode||'fixture'):'fixture',last_success_at:null,demo_reference_at:s.noReference&&s.syncReads>1?null:reference,error:null};}
  else if(path==='/api/items')json={items:[item],data_mode:'fixture'};
  else if(path==='/api/items/a1'){status=s.capsReads>1?(s.itemFailure||200):200;json=s.capsReads>1?s.item:item;}
  else if(path==='/api/sources/s1')json={source_id:'s1',subject:'[合成] 原文',body_text:'项目于2026年12月11日17:00截止。',sent_at:at};
  else if(path==='/api/preferences')json=prefs;
  else if(path==='/api/schedule'){status=s.scheduleFailure||200;json={items:s.entries};}
  else if(path==='/api/notifications')json={items:[],total:0};
  else if(path==='/api/web-push/subscriptions'){const items=s.devices||[];json={items,total:items.length};}
  else if(path==='/api/reminders'&&method==='GET'){
   status=s.reminderFailure||(s.failReadsAfterWrite&&s.writes.length?503:200);
   const id=url.searchParams.get('item_id');json=s.reminderPayload||{items:structuredClone(s.reminders.filter(r=>!id||r.item_id===id))};
  }else if(path==='/api/reminders'&&method==='POST'){
   const payload=req.postDataJSON();s.writes.push({method,path,payload});status=s.failure||201;
   let found=s.reminders.find(r=>r.item_id===payload.item_id&&r.schedule_id===payload.schedule_id&&r.item_revision===payload.item_revision&&r.channel===payload.channel&&Date.parse(r.due_at)===Date.parse(payload.due_at));
   if(!s.failure||s.persist){if(!found){found=reminder('r'+(s.reminders.length+1),payload);s.reminders.push(found);}}
   json=status<300?(s.badPayload||found):{error:{message:'SYNTHETIC_POST_FAILURE'}};
   if(s.writeDelay)await new Promise(r=>setTimeout(r,s.writeDelay));if(s.abortWrite){await route.abort();return;}
  }else if(path.startsWith('/api/reminders/')&&method==='DELETE'){
   s.writes.push({method,path});status=s.failure||204;const found=s.reminders.find(r=>r.id===decodeURIComponent(path.split('/').at(-1)));
   if(found&&(!s.failure||s.persist))found.status='cancelled';json={error:{message:'SYNTHETIC_DELETE_FAILURE'}};
   if(s.writeDelay)await new Promise(r=>setTimeout(r,s.writeDelay));if(s.abortWrite){await route.abort();return;}
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  if(status>=400&&(!json||!json.error))json={error:{message:'SYNTHETIC_READ_FAILURE'}};
  if(status===204)await route.fulfill({status});else await route.fulfill({status,json});
 });
 try{
  await page.goto(base+'#inbox/a1',{waitUntil:'networkidle'});await page.locator('[data-reminder-settings=a1]').click();
  await page.waitForFunction(()=>document.querySelector('#reminder-form')||document.querySelector('#reminder-dialog [role=alert]')||document.querySelector('.reminder-settings-list'));
  await run(page,s);assert.deepEqual(errors,[]);
  assert.ok(s.requests.every(r=>r.startsWith('GET ')||r==='POST /api/reminders'||/^DELETE \/api\/reminders\/[^/]+$/.test(r)),'Only explicit reminder operations may write');
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
const dialog=p=>p.locator('#reminder-dialog');
async function preview(p,{local='2026-12-11T17:00:00',offset='+08:00',schedule='',channel='in_app'}={}){
 await p.locator('#reminder-form [name=local]').fill(local);await p.locator('#reminder-form [name=offset]').fill(offset);
 await p.locator('#reminder-form [name=schedule]').selectOption(schedule);await p.locator('#reminder-form [name=channel]').selectOption(channel);
 await p.locator('#reminder-form button[type=submit]').click();
}
async function confirm(p,action='create'){await p.locator('[data-rc-ack]').check();await p.locator(`[data-rc=${action}]`).click();}
const idle=p=>p.waitForFunction(()=>document.querySelector('#reminder-dialog [data-rc=refresh]')?.disabled===false);
const saved=p=>p.waitForFunction(()=>document.querySelector('.reminder-content')?.textContent.includes('提醒已保存'));
try{
 await mkdir('checks/artifacts',{recursive:true});
 await scenario({},async(p,s)=>{
  assert.match(await dialog(p).innerText(),/合成演示数据.*2026/);assert.match(await dialog(p).innerText(),/尚未按该偏好自动避让/);
  assert.equal(await dialog(p).locator('[data-rc="push-settings"]').innerText(),'启用浏览器推送');
  await p.locator('[data-rc=deadline]').click();await p.locator('#reminder-form button[type=submit]').click();
  assert.equal(s.writes.length,0);assert.equal(await p.locator('[data-rc=create]').isDisabled(),true);await confirm(p);await saved(p);
  assert.equal(s.writes.length,1);assert.equal(s.writes[0].payload.schedule_id,null);assert.equal(s.writes[0].payload.item_revision,1);
  assert.deepEqual(Object.keys(s.writes[0].payload).sort(),['channel','due_at','item_id','item_revision','schedule_id']);
 });results.push('Task deadline preset requires preview and acknowledgement; one reminder POST never creates a schedule or changes task status');
 await scenario({entries:[entry]},async(p,s)=>{assert.equal(await p.locator('[name=schedule]').inputValue(),'');await preview(p,{schedule:'sch1'});await confirm(p);await saved(p);assert.equal(s.writes[0].payload.schedule_id,'sch1');});results.push('Schedule association is explicit and uses the actual selected schedule');
 await scenario({entries:[{...entry,item_revision:2},{...entry,id:'other',item_id:'a-other'},{...entry,id:'cancelled',status:'cancelled'}]},async(p,s)=>{assert.equal(await p.locator('[name=schedule] option').count(),1);await preview(p);await confirm(p);await saved(p);assert.equal(s.writes[0].payload.schedule_id,null);});results.push('Stale, foreign and cancelled schedules are excluded without a guessed replacement');
 await scenario({reminders:[reminder()]},async(p,s)=>{await preview(p,{local:'2026-12-11T09:00:00',offset:'+00:00'});await confirm(p);await saved(p);assert.equal(s.writes.length,0);});results.push('Equivalent existing reminder instants prevent duplicate POST');
 for(const status of ['cancelled','submitted','processing','failed'])await scenario({reminders:[reminder('r1',{status})]},async(p,s)=>{await preview(p);await confirm(p);await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),status==='cancelled'?/没有重新启用/:status==='failed'?/没有重试/:/没有重复创建/);});results.push('Existing cancelled/submitted/processing/failed settings are not re-enabled or re-sent');
 for(const values of [{local:'2026-11-30T17:00:00'},{offset:'+14:30'},{offset:'UTC+8'}])await scenario({},async(p,s)=>{await preview(p,values);assert.equal(await p.locator('[data-rc=create]').count(),0);assert.equal(s.writes.length,0);assert.equal(await dialog(p).locator('[role=alert]').count(),1);});results.push('Past time and invalid offsets fail before writes');
 await scenario({},async(p,s)=>{assert.equal(await p.locator('[name=channel] option[value=email]').isDisabled(),true);assert.equal(await p.locator('[name=channel] option').last().isDisabled(),true);await preview(p);await p.locator('[data-rc-ack]').check();await p.locator('[name=local]').fill('2026-12-12T17:00:00');assert.equal(await p.locator('.schedule-change-preview').count(),0);assert.equal(s.writes.length,0);});results.push('Unavailable channels stay disabled and draft changes invalidate confirmation');
 await scenario({email:'ready'},async(p,s)=>{await preview(p,{channel:'email'});await confirm(p);await saved(p);assert.equal(s.writes[0].payload.channel,'email');assert.match(await dialog(p).innerText(),/送达情况未知/);});results.push('Ready email capability permits record creation without a delivery claim');
 await scenario({email:'ready'},async(p,s)=>{await preview(p,{channel:'email'});s.email='not_implemented';await confirm(p);await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),/尚未开通/);});results.push('Preflight capability downgrade blocks creation');
 await scenario({devices:[pushDevice]},async(p,s)=>{await preview(p,{channel:'web_push'});await confirm(p);await saved(p);assert.equal(s.writes[0].payload.channel,'web_push');assert.match(await dialog(p).innerText(),/送达情况未知/);});results.push('An active device enables Web Push while delivery stays unknown');
 await scenario({devices:[pushDevice]},async(p,s)=>{await preview(p,{channel:'web_push'});s.devices=[{...pushDevice,status:'invalid'}];await confirm(p);await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),/尚未开通/);});results.push('A device revoked or invalidated before confirmation prevents a Web Push write');
 await scenario({scheduleFailure:503},async(p,s)=>{assert.match(await dialog(p).innerText(),/关联日程暂无法核查/);await preview(p);await confirm(p);await saved(p);assert.equal(s.writes[0].payload.schedule_id,null);});results.push('Independent reminders remain usable while schedule reads fail');
 for(const extra of [{notifications:'not_implemented'},{mode:'real'},{noReference:true},{reminderFailure:503},{reminderPayload:{items:[reminder(),reminder()]}},{reminderPayload:{items:[reminder('r1',{item_id:'foreign'})]}}])await scenario(extra,async(p,s)=>{assert.equal(await p.locator('#reminder-form').count(),0);assert.equal(await dialog(p).locator('[role=alert]').count(),1);assert.equal(s.writes.length,0);});results.push('Capability/mode/reference/read/duplicate/ownership errors fail closed');
 for(const extra of [{item:{...item,lifecycle_status:'cancelled'}},{item:{...item,revision:0}},{item:{...item,change_info:{change_type:'update',related_item_ids:[],reasons:['待核查']}}}])await scenario(extra,async(p,s)=>{assert.equal(await p.locator('#reminder-form').count(),0);assert.equal(s.writes.length,0);});results.push('Inactive items, invalid revisions and change candidates cannot create reminders');
 await scenario({},async(p,s)=>{await preview(p);s.item.revision=2;await confirm(p);await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),/事项版本/);});results.push('A changed item revision invalidates the old preview before POST');
 await scenario({entries:[entry]},async(p,s)=>{await preview(p,{schedule:'sch1'});s.entries=[];await confirm(p);await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),/所选日程/);});results.push('Removed schedule association is not silently made independent');
 await scenario({failure:409},async(p,s)=>{await preview(p);await confirm(p);await idle(p);assert.match(await dialog(p).innerText(),/409/);assert.equal(await p.locator('[data-rc=create]').isDisabled(),true);await p.locator('[data-rc=refresh]').click();await p.waitForSelector('#reminder-form');assert.equal(await p.locator('[data-rc=create]').count(),0);assert.equal(s.writes.length,1);});results.push('409 requires fresh read, preview and acknowledgement');
 await scenario({failure:422},async(p,s)=>{await preview(p);await confirm(p);await idle(p);assert.match(await dialog(p).innerText(),/SYNTHETIC_POST_FAILURE/);assert.equal(await p.locator('[data-rc-ack]').isChecked(),false);s.failure=null;await confirm(p);await saved(p);assert.equal(s.writes.length,2);});results.push('Definite validation failure preserves draft and retries only with explicit acknowledgement');
 for(const extra of [{failure:503,persist:true},{abortWrite:true},{badPayload:reminder('wrong',{item_id:'foreign'})}])await scenario(extra,async(p,s)=>{await preview(p);await confirm(p);await saved(p);assert.equal(s.writes.length,1);});results.push('Persisted 5xx, dropped response and wrong ownership reconcile through GET without re-POST');
 await scenario({failure:503},async(p,s)=>{await preview(p);await confirm(p);await idle(p);assert.match(await dialog(p).innerText(),/仍待核查/);assert.equal(await p.locator('[data-rc=create]').isDisabled(),true);await p.keyboard.press('Escape');await p.locator('[data-reminder-settings=a1]').click();await idle(p);assert.equal(await p.locator('#reminder-form [name=local]').isDisabled(),true);s.reminders=[reminder('r1',s.writes[0].payload)];await p.locator('[data-rc=refresh]').click();await saved(p);assert.equal(s.writes.length,1);});results.push('Uncertain POST stays locked across close/reopen until the exact tuple is read');
 await scenario({failReadsAfterWrite:true},async(p,s)=>{await preview(p);await confirm(p);await idle(p);assert.match(await dialog(p).innerText(),/提交结果未知/);s.failReadsAfterWrite=false;await p.locator('[data-rc=refresh]').click();await saved(p);assert.equal(s.writes.length,1);});results.push('Verification failure after successful response stays uncertain and recovers by GET');
 await scenario({reminders:[reminder('r1',{status:'failed'}),reminder('r2',{due_at:'2026-12-12T17:00:00+08:00'})]},async(p,s)=>{await p.locator('[data-rc-record=r1] [data-rc=cancel]').click();assert.equal(s.writes.length,0);assert.equal(await p.locator('[data-rc=remove]').isDisabled(),true);await confirm(p,'remove');await idle(p);assert.match(await dialog(p).innerText(),/这条提醒已取消/);assert.equal(s.writes.length,1);assert.equal(s.reminders[1].status,'pending');});results.push('Explicit single cancellation handles empty 204 and preserves other reminders');
 for(const status of ['submitted','processing','constructor'])await scenario({reminders:[reminder('r1',{status})]},async(p,s)=>{assert.equal(await p.locator('[data-rc-record=r1] [data-rc=cancel]').isDisabled(),true);assert.equal(s.writes.length,0);});results.push('Submitted, processing and unknown states cannot be cancelled');
 await scenario({reminders:[reminder()]},async(p,s)=>{await p.locator('[data-rc=cancel]').click();s.reminders[0].status='processing';await confirm(p,'remove');await idle(p);assert.equal(s.writes.length,0);assert.match(await dialog(p).innerText(),/尚未提交取消/);});results.push('Claiming after preview blocks DELETE in preflight');
 await scenario({reminders:[reminder()],failure:503,persist:true},async(p,s)=>{await p.locator('[data-rc=cancel]').click();await confirm(p,'remove');await idle(p);assert.match(await dialog(p).innerText(),/这条提醒已取消/);assert.equal(s.writes.length,1);});results.push('Lost cancellation response is checked without repeating DELETE');
 await scenario({reminders:[reminder()],failure:503},async(p,s)=>{await p.locator('[data-rc=cancel]').click();await confirm(p,'remove');await idle(p);s.reminders=[];await p.locator('[data-rc=refresh]').click();await idle(p);assert.match(await dialog(p).innerText(),/仍待核查/);assert.equal(s.writes.length,1);});results.push('A missing record does not confirm cancellation');
 await scenario({writeDelay:400},async(p,s)=>{await preview(p);await confirm(p);await p.keyboard.press('Escape');assert.equal(await dialog(p).evaluate(n=>n.open),true);assert.equal(await p.locator('[data-rc=close]').isDisabled(),true);await saved(p);assert.equal(s.writes.length,1);});results.push('Busy confirmation prevents duplicate action and premature close');
 await scenario({item:{...item,title:'<img src=x onerror=window.bad=1>'}},async(p,s)=>{await preview(p);assert.equal(await dialog(p).locator('img,script').count(),0);await p.setViewportSize({width:390,height:844});for(const theme of ['dark','light']){await p.locator(`[data-theme-choice=${theme}]`).evaluate(n=>n.click());assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await p.screenshot({path:`checks/artifacts/reminder-settings-${theme}-mobile.png`,fullPage:true});}await p.locator('[data-rc-ack]').focus();await p.keyboard.press('Space');await p.locator('[data-rc=create]').focus();await p.keyboard.press('Enter');await saved(p);assert.equal(s.writes.length,1);});results.push('Plain text, approved themes, 390px and keyboard confirmation work');
 await writeFile('checks/artifacts/reminder-settings-results.json',JSON.stringify({passed:true,groups:results.length,results,scope:'Controlled synthetic API; only explicit reminder POST/DELETE'},null,2));console.log(JSON.stringify({passed:true,groups:results.length,results},null,2));
}finally{await browser.close();}
