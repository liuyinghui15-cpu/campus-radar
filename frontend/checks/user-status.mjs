import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_STATUS_APP_URL||'http://127.0.0.1:5175/';
await mkdir('checks/artifacts',{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[];
const record=(id,status='undecided')=>({id,revision:4,updated_at:'2026-12-07T08:00:00+08:00',kind:'activity',relevance:'unknown',title:'[合成] 状态事项 '+id,summary:'独立状态联调',category:'讲座',start_at:null,end_at:null,due_at:null,registration_deadline:null,registration_url:null,venue:null,eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'needs_review',review_reasons:[],user_status:status,source_ids:['s'],evidence:[],match_info:{}});
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const state={records:[record('a'),record('b')],patches:[],requests:[],...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();state.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities'){
   status=state.legacy?404:200;
   json=status===404?{error:{message:'MISSING_CAPABILITIES'}}:{data_mode:'fixture',features:{items:state.projection?'not_implemented':'ready',schedule:'not_implemented'}};
  }else if(path==='/api/sync/status')json={status:'idle',mode:'fixture',last_success_at:null,demo_reference_at:'2026-12-07T08:00:00+08:00',error:null};
  else if(['/api/items','/api/events'].includes(path)){
   json={items:structuredClone(state.records),total:state.records.length,data_mode:'fixture',mode:'fixture'};
   if(state.listDelay)await new Promise(resolve=>setTimeout(resolve,state.listDelay));
  }else if(path==='/api/sources/s')json={source_id:'s',subject:'合成来源',sent_at:null,body_text:'合成完整原文。'};
  else if(path.endsWith('/user-status')&&method==='PATCH'){
   const id=decodeURIComponent(path.split('/').at(-2)),payload=request.postDataJSON(),item=state.records.find(item=>item.id===id);
   state.patches.push({id,payload});
   const delay=state.patchDelays?.[id]??state.patchDelay;
   if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
   status=state.patchFailures?.[id]||state.patchFailure||200;
   if(item&&((status===200&&!state.responseMismatch&&!state.responseStatusMismatch)||state.persistBeforeError))item.user_status=payload.user_status;
   if(state.abortWrite){await route.abort('failed');return;}
   json=status!==200?{error:{message:'STATUS_WRITE_REJECTED'}}:state.responseMismatch?{...item,id:'wrong-item',title:'WRONG_STATUS_ITEM'}:state.responseStatusMismatch?{...item,user_status:'completed'}:{...item};
  }else if(path.startsWith('/api/items/')||path.startsWith('/api/events/')){
   const id=decodeURIComponent(path.split('/').at(-1)),item=state.records.find(item=>item.id===id);
   status=state.patches.length&&state.verifyFailure?503:item?200:404;
   json=status===200?(state.detailMismatch?{...item,id:'wrong-item',title:'WRONG_DETAIL_MUST_NOT_RENDER'}:structuredClone(item)):{error:{message:'STATUS_READ_FAILED'}};
   if(state.detailDelay)await new Promise(resolve=>setTimeout(resolve,state.detailDelay));
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json}).catch(()=>{});
 });
 try{
  await page.goto(base+'#inbox/a',{waitUntil:'networkidle'});await page.waitForSelector('.detail h2,.detail [role=alert]');
  await run(page,state);
  assert.deepEqual(errors,[]);
  assert.ok(state.requests.filter(value=>!value.startsWith('GET ')).every(value=>/^PATCH \/api\/items\/[^/]+\/user-status$/.test(value)),'Only personal status may be written');
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
async function saved(page,value){await page.waitForFunction(value=>document.querySelector('#user-status')?.value===value&&!document.querySelector('#user-status')?.disabled&&document.querySelector('#user-status-feedback')?.textContent.includes('已保存'),value);}
try{
 await scenario({records:[
  {...record('a'),source_summaries:[{source_id:'s',source_type:'email',sent_at:'2026-12-07T07:00:00+08:00'}]},
  {...record('old'),start_at:'2027-01-01T08:00:00+08:00',source_summaries:[{source_id:'s',source_type:'email',sent_at:'2026-11-20T08:00:00+08:00'}]},
  record('unknown'),
  {...record('boundary'),source_summaries:[{source_id:'s',source_type:'wechat',sent_at:'2026-11-30T16:00:00Z'}]},
 ]},async(page,state)=>{
  assert.equal(await page.locator('#inbox-date-range').inputValue(),'7');
  assert.equal(await page.locator('.mail-row').count(),3);
  await page.locator('#inbox-source-filter').selectOption('wechat');
  assert.equal(await page.locator('.mail-row').count(),1);
  assert.match(await page.locator('.mail-row').innerText(),/boundary/);
  await page.locator('#inbox-source-filter').selectOption('all');
  await page.locator('#inbox-date-range').selectOption('unknown');
  assert.equal(await page.locator('.mail-row').count(),1);
  await page.locator('#inbox-date-range').selectOption('all');
  assert.equal(await page.locator('.mail-row').count(),4);
  await page.locator('#inbox-date-range').selectOption('custom');
  await page.locator('#inbox-date-from').fill('2026-11-20');
  await page.locator('#inbox-date-from').dispatchEvent('change');
  await page.locator('#inbox-date-to').fill('2026-11-20');
  await page.locator('#inbox-date-to').dispatchEvent('change');
  assert.equal(await page.locator('.mail-row').count(),1);
  await page.screenshot({path:'checks/artifacts/inbox-filters-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(()=>{location.hash='#inbox';});
  await page.waitForSelector('.inbox-tools',{state:'visible'});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.screenshot({path:'checks/artifacts/inbox-filters-mobile.png',fullPage:true});
  assert.equal(state.patches.length,0);
 });results.push('Source-sent date defaults to seven Shanghai calendar days; unknown, old, source and custom ranges remain selectable without writes');
 for(const status of ['ignored','interested','completed']){
  await scenario({},async(page,state)=>{
   await page.locator('#inbox-select-all').check();
   await page.locator(`[data-bulk-status=${status}]`).click();
   assert.equal(state.patches.length,0);
   await page.locator('[data-bulk-cancel]').click();
   assert.equal(state.patches.length,0);
   await page.locator(`[data-bulk-status=${status}]`).click();
   await page.locator('[data-bulk-confirm]').click();
   await page.waitForFunction(()=>document.querySelector('.inbox-bulk-feedback')?.textContent.includes('处理结束'));
   assert.equal(state.patches.length,2);
   assert.ok(state.records.every(item=>item.user_status===status));
   assert.match(await page.locator('.inbox-bulk-feedback').innerText(),/已确认 2 项，失败 0 项，待核查 0 项/);
  });
 }results.push('All three bulk personal statuses require confirmation, support cancellation and reuse only per-item status writes');
 await scenario({patchFailures:{b:422}},async(page,state)=>{
  await page.locator('#inbox-select-all').check();
  await page.locator('[data-bulk-status=ignored]').click();
  await page.locator('[data-bulk-confirm]').click();
  await page.waitForFunction(()=>document.querySelector('.inbox-bulk-feedback')?.textContent.includes('处理结束'));
  assert.match(await page.locator('.inbox-bulk-feedback').innerText(),/已确认 1 项，失败 1 项，待核查 0 项/);
  assert.equal(state.records[0].user_status,'ignored');
  assert.equal(state.records[1].user_status,'undecided');
  assert.equal(await page.locator('[data-inbox-select="b"]').isChecked(),true);
 });results.push('Partial batch failure retains successful writes and selects the failed item for review');
 await scenario({records:[record('a'),record('b'),record('c')],patchDelay:350},async(page,state)=>{
  await page.locator('#inbox-select-all').check();
  await page.locator('[data-bulk-status=completed]').click();
  await page.locator('[data-bulk-confirm]').click();
  await page.locator('[data-bulk-stop]').click();
  await page.waitForFunction(()=>document.querySelector('.inbox-bulk-feedback')?.textContent.includes('处理结束'));
  assert.equal(state.patches.length,1);
  assert.match(await page.locator('.inbox-bulk-feedback').innerText(),/另有 2 项未执行/);
 });results.push('Stopping a batch allows the active request to settle and leaves remaining items unsubmitted');
 await scenario({abortWrite:true,persistBeforeError:true,verifyFailure:true},async(page,state)=>{
  await page.locator('#inbox-select-all').check();
  await page.locator('[data-bulk-status=ignored]').click();
  await page.locator('[data-bulk-confirm]').click();
  await page.waitForFunction(()=>document.querySelector('.inbox-bulk-feedback')?.textContent.includes('处理结束'));
  assert.equal(state.patches.length,2);
  assert.match(await page.locator('.inbox-bulk-feedback').innerText(),/已确认 0 项，失败 0 项，待核查 2 项/);
 });results.push('Lost batch responses with failed GET reconciliation remain explicitly unconfirmed without automatic repeated writes');
 await scenario({},async(page,state)=>{
  await page.locator('#inbox-select-all').check();
  await page.locator('[data-bulk-status=ignored]').click();
  await page.locator('#inbox-source-filter').selectOption('email');
  assert.equal(await page.locator('[data-bulk-confirm]').count(),0);
  assert.equal(state.patches.length,0);
 });results.push('Changing filter scope clears the selection and pending batch confirmation');
 await scenario({projection:true},async(page,state)=>{
  for(const value of ['interested','ignored','completed','undecided']){await page.locator('#user-status').selectOption(value);await saved(page,value);}
  assert.deepEqual(state.patches.map(patch=>patch.payload),['interested','ignored','completed','undecided'].map(user_status=>({user_status})));
  await page.reload({waitUntil:'networkidle'});await page.waitForSelector('#user-status:enabled');assert.equal(await page.locator('#user-status').inputValue(),'undecided');
 });results.push('Modern items status saving works even while multi-kind ingestion is not implemented; four values persist independently');
 await scenario({legacy:true},async(page,state)=>{
  assert.equal(await page.locator('#user-status').isDisabled(),true);assert.match(await page.locator('#user-status-feedback').innerText(),/仅支持读取/);assert.equal(state.patches.length,0);
 });results.push('Capabilities 404 keeps legacy events read-only; no invented legacy write endpoint');
 await scenario({patchDelay:350},async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');
  assert.equal(await page.locator('#user-status').inputValue(),'undecided');assert.equal(await page.locator('#user-status').isDisabled(),true);
  assert.equal(await page.locator('[data-rail-status="已关注"] small').innerText(),'0');
  await page.locator('#user-status').evaluate(control=>{control.value='completed';control.dispatchEvent(new Event('change',{bubbles:true}));});
  await saved(page,'interested');assert.equal(state.patches.length,1);
 });results.push('Saving keeps the confirmed old value/count and blocks duplicate or changed submissions in flight');
 for(const code of [404,409,422])await scenario({patchFailure:code},async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');await page.waitForSelector('#user-status-feedback[role=alert]');
  assert.equal(await page.locator('#user-status').inputValue(),'undecided');assert.equal(await page.locator('[data-rail-status="已关注"] small').innerText(),'0');
  assert.equal(state.patches.length,1);state.patchFailure=null;
  await page.locator('[data-status-action=retry]').click();await saved(page,'interested');assert.equal(state.patches.length,2);
 });results.push('404/409/422 preserve the last read state and intended choice; only explicit retry PATCHes again');
 await scenario({patchFailure:501},async(page,state)=>{
  await page.locator('#user-status').selectOption('completed');await page.waitForSelector('#user-status-feedback[role=alert]');
  assert.equal(await page.locator('#user-status').isDisabled(),true);assert.match(await page.locator('#user-status-feedback').innerText(),/尚未开放/);
  assert.equal(await page.locator('[data-status-action=retry]').count(),0);assert.equal(state.patches.length,1);
 });results.push('501 is an honest read-only state, never a local simulated save');
 for(const options of [{patchFailure:503,persistBeforeError:true},{abortWrite:true,persistBeforeError:true}])await scenario(options,async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');await page.waitForFunction(()=>document.querySelector('#user-status-feedback')?.textContent.includes('已核查'));
  assert.equal(await page.locator('#user-status').inputValue(),'interested');assert.equal(state.patches.length,1);
  assert.equal(await page.locator('[data-rail-status="已关注"] small').innerText(),'1');
 });results.push('A lost response or server error is reconciled by GET and never blindly re-PATCHed');
 await scenario({patchFailure:503},async(page,state)=>{
  await page.locator('#user-status').selectOption('completed');await page.waitForSelector('#user-status-feedback[role=alert]');
  assert.equal(await page.locator('#user-status').inputValue(),'undecided');assert.match(await page.locator('#user-status-feedback').innerText(),/未确认/);
  assert.equal(state.patches.length,1);assert.equal(state.records[0].user_status,'undecided');
 });results.push('An uncertain write that did not persist cannot be shown as success');
 await scenario({abortWrite:true,verifyFailure:true},async(page,state)=>{
  await page.locator('#user-status').selectOption('ignored');await page.waitForFunction(()=>document.querySelector('#user-status-feedback')?.textContent.includes('尚无法核查'));
  assert.equal(await page.locator('#user-status').isDisabled(),true);assert.equal(await page.locator('[data-status-action=retry]').count(),0);
  state.verifyFailure=false;await page.locator('[data-status-action=verify]').click();
  await page.waitForFunction(()=>document.querySelector('#user-status')?.disabled===false);assert.equal(state.patches.length,1);
 });results.push('Unresolved status remains locked with GET-only verification until the current state is known');
 for(const options of [{responseMismatch:true},{responseStatusMismatch:true}])await scenario(options,async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');await page.waitForSelector('#user-status-feedback[role=alert]');
  assert.equal(await page.locator('#user-status').inputValue(),'undecided');assert.equal((await page.locator('#main').innerText()).includes('WRONG_STATUS_ITEM'),false);
  assert.equal(await page.locator('[data-rail-status="已完成"] small').innerText(),'0');assert.equal(state.patches.length,1);
 });results.push('Wrong response item or status is rejected before UI update and reconciled using the requested item');
 await scenario({records:[record('a',[]),record('b')]},async(page,state)=>{
  assert.equal(await page.locator('#user-status').isDisabled(),true);assert.equal(await page.locator('#user-status').inputValue(),'');
  assert.match(await page.locator('#user-status-feedback').innerText(),/无法识别/);
  state.records[0].user_status='ignored';await page.locator('[data-status-action=verify]').click();
  await page.waitForFunction(()=>document.querySelector('#user-status')?.value==='ignored'&&!document.querySelector('#user-status')?.disabled);
  assert.equal(state.patches.length,0);
 });results.push('Malformed personal status is unknown rather than pending; a GET can recover it');
 await scenario({detailMismatch:true},async(page,state)=>{
  assert.equal(await page.locator('#user-status').count(),0);assert.match(await page.locator('.detail [role=alert]').innerText(),/ID 不一致/);
  assert.equal((await page.locator('#main').innerText()).includes('WRONG_DETAIL_MUST_NOT_RENDER'),false);assert.equal(state.patches.length,0);
 });results.push('A detail response for another item never enables a status write');
 await scenario({patchDelays:{a:600,b:40}},async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');await page.locator('[data-item=b]').click();await page.waitForSelector('#user-status:enabled');
  await page.locator('#user-status').selectOption('completed');await saved(page,'completed');await page.waitForTimeout(650);
  assert.equal(await page.locator('#user-status').inputValue(),'completed');assert.match(await page.locator('.detail h2').innerText(),/b$/);
  assert.deepEqual(state.patches.map(patch=>[patch.id,patch.payload.user_status]),[['a','interested'],['b','completed']]);
  assert.equal(await page.locator('[data-rail-status="已关注"] small').innerText(),'1');assert.equal(await page.locator('[data-rail-status="已完成"] small').innerText(),'1');
 });results.push('Overlapping writes on different items retain exact ownership while the user changes selection');
 await scenario({patchDelay:180},async(page,state)=>{
  await page.locator('#user-status').selectOption('interested');state.detailDelay=500;
  await page.locator('[data-item=a]').click();await page.waitForSelector('#user-status:enabled');
  assert.equal(await page.locator('#user-status').inputValue(),'interested');assert.equal(state.patches.length,1);
 });results.push('An old detail GET arriving after PATCH cannot overwrite the newly saved status');
 await scenario({patchDelay:500},async(page,state)=>{
  await page.locator('#user-status').selectOption('completed');state.listDelay=650;
  await page.locator('#inbox-search').fill('状态');await page.waitForTimeout(1100);await page.waitForSelector('#user-status:enabled');
  assert.equal(await page.locator('#user-status').inputValue(),'completed');assert.equal(await page.locator('#inbox-search').inputValue(),'状态');
  assert.equal(state.patches.length,1);
 });results.push('A stale list refresh cannot roll back a newer save or erase the active search');
 await scenario({records:[record('a','interested'),record('b','interested')]},async page=>{
  await page.locator('[data-rail-status="已关注"]').click();await page.waitForSelector('#user-status:enabled');
  await page.locator('#user-status').selectOption('completed');
  await page.waitForFunction(()=>document.querySelector('.detail h2')?.textContent.endsWith('b')&&document.activeElement?.id==='user-status');
  assert.equal(await page.locator('.mail-row').count(),1);assert.equal(await page.locator('[data-item=a]').count(),0);assert.match(page.url(),/#inbox\/b$/);
  await page.locator('#user-status').selectOption('ignored');
  await page.waitForFunction(()=>document.querySelectorAll('.mail-row').length===0&&document.activeElement?.id==='status-filter');
  assert.equal(await page.locator('.detail h2').count(),0);assert.match(page.url(),/#inbox$/);
 });results.push('A changed status removes the filtered row, moves to a matching item, and clears the last detail with usable focus');
 await scenario({patchDelay:250},async(page,state)=>{
  await page.locator('#user-status').selectOption('completed');await page.locator('.settings-link').click();
  await page.waitForTimeout(400);assert.equal(await page.locator('.inbox-page').count(),0);
  await page.locator('[data-page=inbox]').click();await page.waitForSelector('#user-status:enabled');
  assert.equal(await page.locator('#user-status').inputValue(),'completed');assert.equal(state.patches.length,1);
 });results.push('A late save updates its own data while another page stays visible');
 await scenario({patchFailure:422},async(page,state)=>{
  const hash=new URL(page.url()).hash;await page.locator('.skip').focus();await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(()=>document.activeElement?.id),'main');assert.equal(new URL(page.url()).hash,hash);
  await page.locator('#user-status').selectOption('interested');await page.waitForSelector('[data-status-action=retry]');
  await page.locator('[data-status-action=retry]').focus();state.patchFailure=null;await page.keyboard.press('Enter');await saved(page,'interested');
  await page.locator('[data-source]').focus();await page.keyboard.press('Enter');await page.waitForSelector('.source-body');
  await page.keyboard.press('Escape');assert.equal(await page.locator('.source-panel').count(),0);assert.equal(await page.locator('[data-source]').evaluate(button=>button===document.activeElement),true);
 });results.push('Skip-to-content preserves the route; retry and source open/close work from the keyboard');
 await scenario({patchFailure:422},async page=>{
  await page.locator('#user-status').selectOption('completed');await page.waitForSelector('#user-status-feedback[role=alert]');
  for(const theme of ['dark','light']){await page.locator(`[data-theme-choice=${theme}]`).click();await page.waitForTimeout(350);await page.screenshot({path:`checks/artifacts/user-status-${theme}-desktop.png`,fullPage:true});}
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:'checks/artifacts/user-status-error-mobile.png',fullPage:true});
 });results.push('Status feedback, failure recovery and approved themes fit a 390px detail');
 await writeFile('checks/artifacts/user-status-results.json',JSON.stringify({result:'passed',groups:results.length,checks:results,scope:'Controlled synthetic responses; no real mailbox, model, schedule or outbound sends'},null,2));
 console.log(JSON.stringify({result:'passed',groups:results.length,checks:results},null,2));
}finally{await browser.close();}
