import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_PERSONAL_APP_URL||'http://127.0.0.1:5175/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[];
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const item={id:'activity',revision:1,updated_at:'2026-12-07T08:00:00+08:00',kind:'activity',relevance:'opportunity',title:'[合成] 确认活动',summary:'用于异常路径联调',category:'讲座',start_at:'2026-12-09T19:00:00+08:00',end_at:'2026-12-09T20:00:00+08:00',due_at:'2026-12-08T18:00:00+08:00',venue:'示例教室',eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'needs_review',review_reasons:['资格未知'],user_status:'undecided',source_ids:['s'],evidence:[],match_info:{}};
 const preferences={interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:false,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:'Asia/Shanghai'};
 const state={...options,entries:[],posts:[],requests:[],item,preferences};
 const record=payload=>({...payload,id:'schedule-'+(state.entries.length+1),item_id:payload.item_id??null,item_revision:payload.item_revision??null,status:'confirmed',review_reasons:[],updated_at:'2026-12-07T08:00:00+08:00'});
 if(options.existing)state.entries.push(record({entry_type:'accepted_item',title:item.title,start_at:item.start_at,end_at:item.end_at,item_id:item.id,item_revision:1}));
 if(options.existing)item.revision=2;
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();state.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities'){status=state.capMissing?404:state.capError?503:200;json=status===200?{data_mode:'fixture',features:{items:'ready',schedule:state.unavailable?'not_implemented':'ready'}}:{error:{message:'CAPABILITY_READ_FAILED'}};}
  else if(path==='/api/sync/status')json={mode:'fixture',status:'idle',last_success_at:null,demo_reference_at:'2026-12-07T08:00:00+08:00',error:null};
  else if(['/api/items','/api/events'].includes(path))json={items:[item],total:1,data_mode:'fixture',mode:'fixture'};
  else if(['/api/items/activity','/api/events/activity'].includes(path))json=item;
  else if(path==='/api/sources/s')json={source_id:'s',subject:'合成通知',body_text:'完整合成通知正文',sent_at:null};
  else if(path==='/api/preferences'&&method==='GET')json=preferences;
  else if(path==='/api/preferences'){
   if(state.preferenceFailure){status=503;json={error:{message:'PREFERENCE_SAVE_FAILED'}};}
   else{if(state.preferenceDelay)await new Promise(resolve=>setTimeout(resolve,state.preferenceDelay));Object.assign(preferences,route.request().postDataJSON());json=preferences;}
  }else if(path==='/api/schedule'&&method==='GET'){
   if(state.scheduleFailure){status=503;json={error:{message:'SCHEDULE_READ_FAILED'}};}else json={items:state.entries};
  }else if(path==='/api/schedule'&&method==='POST'){
   const payload=route.request().postDataJSON();state.posts.push(payload);
   if(state.mode==='conflict'&&state.posts.length===1){item.revision++;if(state.cancelOnConflict)item.lifecycle_status='cancelled';status=409;json={error:{message:'SCHEDULE_CONFLICT'}};}
   else if(state.mode==='reject'){status=422;json={error:{message:'INVALID_PERSONAL_TIME'}};}
   else if(['commit-lost','lost'].includes(state.mode)){if(state.mode==='commit-lost')state.entries.push(record(payload));await route.abort('failed');return;}
   else{status=201;json={entry:record(payload),reminders:[]};state.entries.push(json.entry);}
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json});
 });
 try{await run(page,state);assert.deepEqual(errors,[]);}catch(error){console.error(JSON.stringify({options,dialog:await page.locator('#plan-content').innerText(),requests:state.requests,posts:state.posts}));throw error;}finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
async function preview(page){await page.goto(base+'#inbox',{waitUntil:'networkidle'});await page.waitForSelector('.detail h2');await page.locator('[data-plan]').click();await page.waitForSelector('#pt-acknowledge');}
async function confirm(page){await page.locator('#pt-acknowledge').check();await page.locator('[data-pt-action=confirm]').click();}
try{
 await scenario({unavailable:true},async(page,state)=>{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});assert.match(await page.locator('#main').innerText(),/尚未开放个人时间/);
  assert.equal(state.requests.some(path=>/preferences|schedule$/.test(path)),false);
  await page.locator('nav [data-page=inbox]').click();await page.waitForSelector('[data-plan]');assert.equal(await page.locator('[data-plan]').isDisabled(),true);
 });results.push('Unavailable capability blocks personal-time reads/writes and activity confirmation');
 await scenario({capMissing:true},async(page,state)=>{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});assert.match(await page.locator('#main').innerText(),/尚未开放个人时间/);assert.equal(state.requests.some(path=>/preferences|schedule$/.test(path)),false);
 });results.push('A missing capabilities endpoint ends in explicit unavailability, not permanent loading');
 await scenario({capError:true},async(page,state)=>{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.waitForSelector('.personal-time [role=alert]');assert.match(await page.locator('#main').innerText(),/CAPABILITY_READ_FAILED/);
  state.capError=false;await page.locator('[data-api-retry]').click();await page.waitForSelector('.calendar-layout');assert.equal(state.posts.length,0);
 });results.push('Capability errors on calendar remain visible and can be retried');
 await scenario({mode:'conflict'},async(page,state)=>{
  await preview(page);await confirm(page);await page.waitForSelector('#plan-content [role=alert]');
  assert.match(await page.locator('#plan-content').innerText(),/更新或取消/);assert.equal(state.posts.length,1);
  await page.locator('[data-pt-action=refresh-plan]').click();await page.waitForSelector('#pt-acknowledge');
  assert.equal(await page.locator('#pt-acknowledge').isChecked(),false);assert.equal(await page.locator('[data-pt-action=confirm]').isDisabled(),true);assert.equal(state.posts.length,1);
  await confirm(page);await page.waitForSelector('.pt-success');assert.deepEqual(state.posts.map(post=>post.item_revision),[1,2]);assert.equal(state.entries.length,1);
 });results.push('409 clears confirmation; refresh requires a new acknowledgement and current revision');
 await scenario({mode:'conflict',cancelOnConflict:true},async(page,state)=>{
  await preview(page);await confirm(page);await page.waitForSelector('[data-pt-action=refresh-plan]');await page.locator('[data-pt-action=refresh-plan]').click();
  await page.waitForFunction(()=>document.querySelector('#plan-content')?.textContent.includes('不是可确认'));
  assert.equal(await page.locator('#pt-acknowledge').count(),0);assert.equal(state.posts.length,1);assert.equal(state.entries.length,0);
 });results.push('A newly cancelled activity cannot be reconfirmed after a stale-version response');
 await scenario({mode:'reject'},async(page,state)=>{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.waitForSelector('[data-pt-action=manual]');await page.locator('[data-pt-action=manual]').click();
  await page.locator('#pt-manual [name=title]').fill('保留这份编辑');await page.locator('#pt-manual [name=start]').fill('2026-12-09T12:00');await page.locator('#pt-manual [name=end]').fill('2026-12-09T11:00');
  await page.locator('#pt-manual button[type=submit]').click();await page.waitForSelector('#plan-content [role=alert]');assert.equal(state.posts.length,0);
  await page.locator('#pt-manual [name=end]').fill('2026-12-09T13:00');await page.locator('#pt-manual button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#plan-content')?.textContent.includes('INVALID_PERSONAL_TIME'));
  assert.equal(await page.locator('#pt-manual [name=title]').inputValue(),'保留这份编辑');state.mode='normal';await page.locator('#pt-manual button[type=submit]').click();await page.waitForSelector('.pt-success');assert.equal(state.entries.length,1);
 });results.push('Invalid intervals do not POST; server rejection retains the manual form for recovery');
 await scenario({preferenceFailure:true},async(page,state)=>{
  await page.goto(base+'#settings',{waitUntil:'networkidle'});await page.waitForSelector('#pt-preferences');await page.locator('[name=interests]').fill('保留兴趣，设计');
  await page.locator('#pt-preferences button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#pt-preference-message')?.textContent.includes('PREFERENCE_SAVE_FAILED'));
  assert.equal(await page.locator('[name=interests]').inputValue(),'保留兴趣，设计');assert.deepEqual(state.preferences.interests,[]);
  state.preferenceFailure=false;await page.locator('#pt-preferences button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#pt-preference-message')?.textContent.includes('偏好已保存'));
  assert.deepEqual(state.preferences.interests,['保留兴趣','设计']);
 });results.push('Preference save failures keep edits; success reflects the returned server preferences');
 await scenario({preferenceDelay:200},async(page,state)=>{
  await page.goto(base+'#settings',{waitUntil:'networkidle'});await page.waitForSelector('#pt-preferences');await page.locator('[name=timezone]').fill('UTC');await page.locator('#pt-preferences button[type=submit]').click();
  await page.locator('nav [data-page=calendar]').click();await page.waitForFunction(()=>document.querySelector('.calendar-timezone')?.textContent==='UTC');await page.locator('[data-pt-action=manual]').click();assert.equal(await page.locator('#pt-manual [name=offset]').inputValue(),'+00:00');assert.equal(state.posts.length,0);
 });results.push('A late preference response updates the current calendar; new intervals default to the selected timezone offset');
 await scenario({mode:'commit-lost'},async(page,state)=>{
  await preview(page);await page.locator('#pt-acknowledge').check();await page.locator('[data-pt-action=confirm]').dblclick();await page.waitForSelector('.pt-success');
  assert.match(await page.locator('.pt-success').innerText(),/已查询到/);assert.equal(state.posts.length,1);assert.equal(state.entries.length,1);
 });results.push('Lost POST response is reconciled through GET; double click does not send twice');
 await scenario({mode:'lost'},async(page,state)=>{
  await preview(page);await confirm(page);await page.waitForSelector('[data-pt-action=verify-save]');assert.equal(await page.locator('[data-pt-action=confirm]').isDisabled(),true);
  await page.locator('[data-pt-action=verify-save]').click();await page.waitForFunction(()=>document.querySelector('#plan-content')?.textContent.includes('暂未查询到'));
  assert.equal(state.posts.length,1);assert.equal(state.entries.length,0);assert.equal(await page.locator('.pt-success').count(),0);
 });results.push('Uncertain persistence stays uncertain; verification never blindly repeats POST');
 await scenario({scheduleFailure:true},async(page,state)=>{
  await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.waitForSelector('.personal-time [role=alert]');assert.match(await page.locator('#main').innerText(),/SCHEDULE_READ_FAILED/);
  state.scheduleFailure=false;await page.locator('[data-pt-action=reload]').click();await page.waitForSelector('.calendar-layout');assert.equal(state.posts.length,0);
 });results.push('Schedule loading errors are explicit and recover without fixture fallback');
 await scenario({existing:true},async(page,state)=>{
  await page.goto(base+'#inbox',{waitUntil:'networkidle'});await page.waitForSelector('[data-plan]');await page.locator('[data-plan]').click();await page.waitForFunction(()=>document.querySelector('#plan-content')?.textContent.includes('来源版本已变化'));
  assert.equal(await page.locator('#pt-acknowledge').count(),0);assert.equal(state.posts.length,0);assert.equal(state.entries[0].item_revision,1);
 });results.push('An older accepted revision is preserved rather than silently overwritten or duplicated');
 await mkdir('checks/artifacts',{recursive:true});await writeFile('checks/artifacts/personal-time-error-results.json',JSON.stringify({result:'passed',checks:results,scope:'Controlled synthetic API responses; no real mailbox/model/reminders'},null,2));
 console.log(JSON.stringify({result:'passed',checks:results},null,2));
}finally{await browser.close();}
