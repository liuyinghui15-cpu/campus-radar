import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_MUSE_APP_URL||'http://127.0.0.1:5175/';
await mkdir('checks/artifacts',{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const results=[],quote='合成活动明确在19:00开始',answer='依据指定的合成通知，这项活动19:00开始。';
const greeting='你好，我是 Muse。你可以告诉我事项名称和想了解的问题，例如「校园创意讲座在哪举行」；也可以点击「查看推荐事项」寻找相关来信。';
const item=(id='activity',extra={})=>({id,revision:1,updated_at:'2026-12-07T08:00:00+08:00',kind:'activity',relevance:'opportunity',title:'[合成] 可核查活动',summary:'合成联调',category:'讲座',start_at:'2026-12-09T19:00:00+08:00',end_at:'2026-12-09T20:00:00+08:00',due_at:null,venue:'示例教室',eligibility_text:null,action_url:null,lifecycle_status:'active',review_status:'needs_review',review_reasons:['需核对条件'],user_status:'undecided',source_ids:['s1','s2'],evidence:[{source_id:'s2',field:'start_at',quote}],match_info:{time_conflict:'unknown',eligibility_status:'unknown',reasons:[]},...extra});
const suggestion=(id='activity',extra={})=>({item_id:id,reason:'与查询相关，请自行核对条件。',proposed_start_at:null,proposed_end_at:null,review_reasons:[],...extra});
const modelReply=()=>({
 data_mode:'fixture',ranking:{requested_mode:'model',used_mode:'model',status:'model'},
 citations:[{source_id:'s2',quote}],
 suggestions:[suggestion('activity',{reason:quote,citations:[{source_id:'s2',quote}]})],
 warnings:['已采用可选模型重排，推荐依据为逐字核验的原文摘录，含义与适用条件需人工核对。'],
});
async function scenario(options,run){
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 const state={features:{items:'ready',schedule:'ready',chat:'ready',recommend:'ready'},record:item(),requests:[],posts:[],entries:[],citations:[{source_id:'s2',quote}],suggestions:[suggestion()],...options};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();state.requests.push(method+' '+path);
  let status=200,json;
  if(path==='/api/capabilities'){status=state.capFailure||200;json=status===200?{data_mode:'fixture',features:state.features}:{error:{message:'CAPABILITY_FAILURE'}};}
  else if(path==='/api/sync/status')json={status:'idle',mode:'fixture',last_success_at:null,demo_reference_at:'2026-12-07T08:00:00+08:00',error:null};
  else if(path==='/api/items')json={items:[state.record],total:1,data_mode:'fixture'};
  else if(path.startsWith('/api/items/')){
   const id=decodeURIComponent(path.split('/').at(-1));
   if(state.detailDelay)await new Promise(resolve=>setTimeout(resolve,state.detailDelay));
   if(id!==state.record.id&&!state.itemRepaired){status=404;json={error:{message:'UNKNOWN_ITEM'}};}
   else json=state.detailMismatch?{...state.record,id:'wrong-item',title:'WRONG_ITEM_MUST_NOT_RENDER'}:{...state.record,id};
  }else if(path.startsWith('/api/sources/')){
   const id=decodeURIComponent(path.split('/').at(-1));
   if(state.sourceFailure){status=503;json={error:{message:'SOURCE_FAILURE'}};}
   else json={source_id:state.sourceMismatch?'wrong-source':id,subject:state.sourceMismatch?'WRONG_SOURCE_MUST_NOT_RENDER':state.quoteInSubject?quote:'[合成] 指定来源 '+id,body_text:state.sourceBody??(state.quoteMissing||state.quoteInSubject?'合成正文没有相应引文。':quote+'。另一条完整合成信息。'),sent_at:null,attachments:state.attachments||[]};
  }else if(path.startsWith('/api/assistant/')){
   state.posts.push({path,body:route.request().postDataJSON()});
   if(state.delay)await new Promise(resolve=>setTimeout(resolve,state.delay));
   status=state.assistantFailure||200;
   json=status===200?(state.reply??{...(path.endsWith('/chat')?{answer:state.answer??answer,citations:state.citations}:{ranking:{requested_mode:'rule',used_mode:'rule',status:'rule'}}),suggestions:state.suggestions,warnings:state.warnings||[],data_mode:state.replyMode||'fixture'}):{error:{message:'ASSISTANT_FAILURE'}};
  }else if(path==='/api/preferences')json={interests:[],goals:[],background_text:'',available_intervals:[],quiet_hours:{enabled:false,start:'22:00',end:'08:00'},commute_buffer_minutes:15,timezone:'Asia/Shanghai'};
  else if(path==='/api/schedule'&&method==='GET')json={items:state.entries};
  else if(path==='/api/schedule'&&method==='POST'){
   const body=route.request().postDataJSON();state.posts.push({path,body});
   if(state.conflict){state.conflict=false;state.record.revision++;status=409;json={error:{message:'ITEM_CHANGED'}};}
   else{const entry={...body,id:'schedule-1',status:'confirmed',review_reasons:[],updated_at:'2026-12-07T08:00:00+08:00'};state.entries.push(entry);json={entry,reminders:[]};}
  }else{status=501;json={error:{message:'UNEXPECTED_ENDPOINT'}};}
  await route.fulfill({status,json}).catch(()=>{});
 });
 try{
  await page.goto(base+'#muse',{waitUntil:'networkidle'});
  await page.waitForSelector('.api-muse');
  await run(page,state);
  assert.deepEqual(errors,[]);
  assert.ok(state.posts.every(post=>['/api/assistant/chat','/api/assistant/recommend','/api/schedule'].includes(post.path)));
 }finally{await page.unrouteAll({behavior:'wait'});await page.close();}
}
async function ask(page,text='活动几点开始？'){
 await page.waitForFunction(()=>document.querySelector('#chat-input')?.disabled===false);
 await page.locator('#chat-input').fill(text);await page.locator('#muse-api-form').evaluate(form=>form.requestSubmit());
}
async function settled(page){await page.waitForFunction(()=>document.querySelector('#muse-api-form button')?.disabled===false);}
try{
 await scenario({reply:modelReply()},async(page,state)=>{
  await page.locator('[data-muse-mode=recommend]').click();
  assert.equal(await page.locator('[data-muse-model]').isChecked(),false);
  assert.match(await page.locator('[data-muse-model]').locator('..').innerText(),/候选事项标识和标题.*规则理由.*待核对项.*已验证引文/);
  await page.locator('[data-muse-model]').check();
  await ask(page,'查看合成活动');await settled(page);
  assert.deepEqual(state.posts,[{path:'/api/assistant/recommend',body:{query:'查看合成活动',window_start:null,window_end:null,max_results:5,ranking_mode:'model'}}]);
  assert.ok(state.requests.includes('GET /api/sources/s2'));
  assert.match(await page.locator('.muse-warning').innerText(),/已采用可选模型重排/);
  assert.match(await page.locator('.candidate').innerText(),new RegExp(quote));
  assert.match(await page.locator('.candidate-warning').innerText(),/资格背景未知/);
  assert.equal(state.entries.length,0);
  await page.screenshot({path:'checks/artifacts/muse-model-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(await page.locator('[data-muse-model]').isChecked(),true);
  await page.screenshot({path:'checks/artifacts/muse-model-mobile.png',fullPage:true});
  await page.locator('[data-muse-citation]').click();await page.waitForSelector('.muse-source-view mark');
  assert.equal(await page.locator('.muse-source-view mark').innerText(),quote);
 });results.push('Explicit model choice sends ranking_mode, verifies per-item evidence and opens the exact quotation without schedule writes');
 for(const ranking of [undefined,{requested_mode:'rule',used_mode:'rule',status:'rule'}]){
  const reply={data_mode:'fixture',suggestions:[suggestion()],warnings:['本地规则结果']};
  if(ranking)reply.ranking=ranking;
  await scenario({reply},async(page,state)=>{
   await page.locator('[data-muse-mode=recommend]').click();await page.locator('[data-muse-model]').check();
   await ask(page);await settled(page);
   assert.equal(await page.locator('.candidate').count(),0);
   assert.match(await page.locator('.conversation [role=alert]').innerText(),/未确认本次模型重排请求/);
   assert.equal(state.posts.length,1);
   assert.equal(state.entries.length,0);
  });
 }results.push('An explicit model request with missing or rule-only ranking metadata is rejected instead of silently showing rule results');
 for(const status of ['fallback_unavailable','fallback_timeout','fallback_invalid_response','fallback_insufficient_evidence']){
  await scenario({reply:{data_mode:'fixture',ranking:{requested_mode:'model',used_mode:'rule',status},suggestions:[suggestion()],warnings:['模型未能通过本次核验，已返回本地规则结果。']}},async(page,state)=>{
   await page.locator('[data-muse-mode=recommend]').click();await page.locator('[data-muse-model]').check();
   await ask(page);await settled(page);
   assert.match(await page.locator('.muse-warning').innerText(),/已返回本地规则结果/);
   assert.equal(await page.locator('.candidate').count(),1);
   assert.equal(state.posts.length,1);
   assert.equal(state.entries.length,0);
  });
 }results.push('Unavailable, timeout, invalid-output and insufficient-evidence fallbacks retain rule candidates with an explicit status');
 for(const mutate of [reply=>reply.suggestions[0].citations=[],reply=>reply.suggestions[0].reason='UNSUPPORTED_MODEL_REASON',reply=>reply.ranking.used_mode='rule']){
  const reply=modelReply();mutate(reply);
  await scenario({reply},async(page,state)=>{
   await page.locator('[data-muse-mode=recommend]').click();await page.locator('[data-muse-model]').check();await ask(page);await settled(page);
   assert.equal(await page.locator('.candidate').count(),0);
   assert.doesNotMatch(await page.locator('.conversation').innerText(),/UNSUPPORTED_MODEL_REASON/);
   assert.match(await page.locator('.conversation [role=alert]').innerText(),/模型推荐缺少|推荐排序状态无效|推荐排序状态与本次请求不一致/);
   assert.equal(state.entries.length,0);
  });
 }results.push('Model responses with no citations, unsupported reasons or contradictory ranking metadata are rejected');
 await scenario({reply:modelReply(),quoteMissing:true},async(page,state)=>{
  await page.locator('[data-muse-mode=recommend]').click();await page.locator('[data-muse-model]').check();await ask(page);await settled(page);
  assert.equal(await page.locator('.candidate').count(),0);
  assert.match(await page.locator('.chat-message.assistant').innerText(),/来源核查未通过/);
  assert.equal(state.posts.length,1);
  assert.equal(state.entries.length,0);
 });results.push('A stale source hides model reasons and supports GET-only rechecking');
 await scenario({reply:modelReply(),record:item('activity',{source_ids:['s1'],evidence:[]})},async(page,state)=>{
  await page.locator('[data-muse-mode=recommend]').click();await page.locator('[data-muse-model]').check();await ask(page);await settled(page);
  assert.match(await page.locator('.candidate [role=alert]').innerText(),/模型引文与当前事项证据不一致/);
  assert.equal(await page.locator('[data-muse-plan]').count(),0);
  assert.equal(state.entries.length,0);
 });results.push('An otherwise valid model citation cannot attach to a different item source or stale item evidence');
 await scenario({reply:{data_mode:'fixture',response_kind:'greeting',answer:greeting,citations:[],suggestions:[],warnings:[]}},async(page,state)=>{
  await ask(page,'你好');await settled(page);
  assert.match(await page.locator('.chat-message.assistant').innerText(),/你好，我是 Muse/);
  assert.equal(await page.locator('.chat-message.assistant [role=alert]').count(),0);
  assert.equal(await page.locator('.chat-message.assistant [data-muse-prompt]').isEnabled(),true);
  assert.equal(state.requests.some(path=>path.startsWith('GET /api/sources/')),false);
  assert.equal(await page.locator('#chat-input').inputValue(),'');
  state.reply=null;await ask(page);await settled(page);
  assert.match(await page.locator('.chat-message.assistant').last().innerText(),/依据指定/);
  assert.ok(state.requests.includes('GET /api/sources/s2'));
 });results.push('Fixed greetings render without source requests and subsequent factual answers still verify citations');
 await scenario({reply:{data_mode:'fixture',response_kind:'greeting',answer:'UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE',citations:[],suggestions:[],warnings:[]}},async(page)=>{
  await ask(page,'你好');await settled(page);
  assert.doesNotMatch(await page.locator('.conversation').innerText(),/UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE/);
  assert.match(await page.locator('.conversation [role=alert]').innerText(),/问候响应格式无效/);
 });results.push('A greeting marker cannot bypass citation checks for arbitrary factual content');
 await scenario({},async(page,state)=>{
  await page.locator('[data-muse-prompt]').click();await settled(page);
  assert.deepEqual(state.posts,[{path:'/api/assistant/recommend',body:{query:'查看值得关注的事项',window_start:null,window_end:null,max_results:5}}]);
  assert.equal(await page.locator('[data-muse-mode=recommend]').getAttribute('aria-pressed'),'true');
  assert.equal(await page.locator('.candidate').count(),1);
  assert.doesNotMatch(await page.locator('.conversation').innerText(),/本周/);
 });results.push('The recommendation shortcut explicitly selects the recommendation endpoint and labels its actual scope');
 await scenario({warnings:['使用可解释的本地规则排序；未调用模型，也未保存安排。']},async(page,state)=>{
  await page.locator('[data-muse-prompt]').click();await settled(page);
  assert.match(await page.locator('.muse-warning').innerText(),/使用可解释的本地规则排序/);
  assert.match(await page.locator('.muse-warning').innerText(),/未调用模型/);
  assert.equal(state.posts.length,1);
  assert.equal(state.posts[0].path,'/api/assistant/recommend');
  assert.equal(await page.locator('[data-muse-plan]').count(),1);
  assert.equal(state.entries.length,0);
  assert.equal(state.posts.some(post=>post.path==='/api/schedule'),false);
 });results.push('Recommendation exposes the deterministic rule baseline and model-unavailable reason without writing a schedule');
 await scenario({features:{items:'ready',schedule:'ready',chat:'unavailable',recommend:'ready'}},async(page,state)=>{
  assert.equal(await page.locator('#chat-input').isDisabled(),true);
  assert.equal(await page.locator('[data-muse-prompt]').isEnabled(),true);
  await page.locator('[data-muse-prompt]').click();await settled(page);
  assert.equal(state.posts[0].path,'/api/assistant/recommend');
 });results.push('A ready recommendation shortcut works independently of unavailable chat');
 await scenario({features:{items:'ready',schedule:'ready',chat:'ready',recommend:'unavailable'}},async(page,state)=>{
  await page.waitForFunction(()=>document.querySelector('#chat-input')?.disabled===false);
  assert.equal(await page.locator('[data-muse-prompt]').isDisabled(),true);
  assert.equal(state.posts.length,0);
 });results.push('Recommendation shortcuts obey recommendation capability even when chat is ready');
 await scenario({citations:[],suggestions:[],answer:'UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE'},async(page,state)=>{
  await ask(page,'看看本周值得关注的事项');await settled(page);
  assert.doesNotMatch(await page.locator('.chat-message.assistant').innerText(),/UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE/);
  await page.locator('[data-muse-prompt]').click();await settled(page);
  assert.deepEqual(state.posts.map(post=>post.path),['/api/assistant/chat','/api/assistant/recommend']);
  assert.equal(await page.locator('[data-muse-mode=recommend]').getAttribute('aria-pressed'),'true');
 });results.push('An uncited broad chat reply offers an explicit recommendation recovery without exposing its answer');
 await scenario({features:{items:'not_implemented',chat:'not_implemented',recommend:'unavailable'}},async(page,state)=>{
  assert.equal(await page.locator('#chat-input').isDisabled(),true);
  assert.match(await page.locator('.composer').innerText(),/尚未开放/);
  await page.locator('[data-muse-mode=recommend]').click();assert.match(await page.locator('.composer').innerText(),/暂不可用/);
  assert.equal(state.posts.length,0);
 });results.push('Chat/recommend capability gates are independent and never call an unavailable service');
 for(const status of [404,503])await scenario({capFailure:status},async(page,state)=>{
  assert.equal(await page.locator('#chat-input').isDisabled(),true);
  assert.equal(state.posts.length,0);state.capFailure=null;
  await page.locator('[data-muse-check]').click();await page.waitForFunction(()=>document.querySelector('#chat-input')?.disabled===false);
 });results.push('Capability 404 and 503 are explicit and recover by GET without fixture answers');
 await scenario({},async(page,state)=>{
  await ask(page);await settled(page);
  assert.match(await page.locator('.chat-message.assistant').innerText(),/依据指定/);
  assert.match(await page.locator('.candidate').innerText(),/时间冲突未知/);
  assert.match(await page.locator('.candidate').innerText(),/资格背景未知/);
  assert.deepEqual(state.posts,[{path:'/api/assistant/chat',body:{message:'活动几点开始？'}}]);
  assert.ok(state.requests.includes('GET /api/sources/s2'));
  await page.locator('[data-muse-citation]').click();await page.waitForSelector('.muse-source-view mark');
  assert.equal(await page.locator('.muse-source-view mark').innerText(),quote);
  assert.match(await page.locator('.muse-source-view h3').innerText(),/s2/);
  await page.locator('[data-muse-close-source]').click();assert.equal(await page.locator('.candidate').count(),1);
 });results.push('Chat uses the contracted payload, verifies the exact cited source and retains unknown match states');
 await scenario({quoteInSubject:true},async(page)=>{
  await ask(page);await settled(page);
  assert.match(await page.locator('.chat-message.assistant').innerText(),/依据指定/);
  await page.locator('[data-muse-citation]').click();
  await page.waitForSelector('.muse-source-view h3 mark');
  assert.equal(await page.locator('.muse-source-view h3 mark').innerText(),quote);
  assert.equal(await page.locator('.muse-source-view .source-body mark').count(),0);
 });results.push('A title-only citation verifies the answer and highlights the exact source title');
 for(const options of [{sourceMismatch:true},{quoteMissing:true},{sourceFailure:true}])await scenario(options,async(page,state)=>{
  await ask(page);await settled(page);
  assert.equal((await page.locator('#main').innerText()).includes(answer),false);
  assert.equal((await page.locator('#main').innerText()).includes('WRONG_SOURCE_MUST_NOT_RENDER'),false);
  assert.equal(await page.locator('.candidate').count(),0);
  state.sourceMismatch=false;state.quoteMissing=false;state.sourceFailure=false;
  await page.locator('[data-muse-recheck]').click();await settled(page);
  assert.match(await page.locator('.chat-message.assistant').innerText(),/依据指定/);
  assert.equal(state.posts.length,1,'Evidence retries must only GET, not repeat the model request');
 });results.push('Wrong source identity, missing quotes and source failures withhold answers; source recheck only GETs');
 await scenario({},async(page,state)=>{
  await ask(page);await settled(page);state.sourceMismatch=true;
  await page.locator('[data-muse-citation]').click();await page.waitForSelector('.muse-source-view [role=alert]');
  assert.equal(await page.locator('.muse-source-view .source-body').count(),0);
  assert.equal(await page.locator('.muse-source-view mark').count(),0);
  assert.equal((await page.locator('#main').innerText()).includes('WRONG_SOURCE_MUST_NOT_RENDER'),false);
  assert.equal((await page.locator('.chat-message.assistant').innerText()).includes(answer),false);
 });results.push('Opening a previously verified citation rereads and rejects a newly mismatched source');
 await scenario({detailDelay:600},async(page,state)=>{
  const detail=page.waitForRequest('**/api/items/activity');
  await ask(page);await detail;
  state.sourceMismatch=true;await page.locator('[data-muse-citation]').click();
  await page.waitForSelector('.muse-source-view [role=alert]');
  await settled(page);await page.locator('[data-muse-close-source]').click();
  assert.equal(await page.locator('.candidate').count(),0);
  assert.equal((await page.locator('.chat-message.assistant').innerText()).includes(answer),false);
 });results.push('Late candidate details cannot restore suggestions after their reply source fails revalidation');
 for(const citations of [[{source_id:'',quote}],[{quote}],[{source_id:[],quote}],[{source_id:'s2',quote:''}]])await scenario({citations},async(page,state)=>{
  await ask(page);await settled(page);
  assert.match(await page.locator('.conversation [role=alert]').innerText(),/引文来源/);
  assert.equal(state.requests.includes('GET /api/sources/s1'),false);
  assert.equal(state.requests.includes('GET /api/sources/s2'),false);
 });results.push('Missing, blank or malformed citation IDs never fall back to the primary source');
 await scenario({citations:[],suggestions:[],answer:'UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE'},async(page,state)=>{
  await ask(page);await settled(page);
  assert.match(await page.locator('.chat-message.assistant [role=alert]').innerText(),/没有提供可核实引文/);
  assert.doesNotMatch(await page.locator('.chat-message.assistant').innerText(),/UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE/);
  assert.equal(await page.locator('.candidate').count(),0);
  await page.locator('[data-muse-recheck]').click();await settled(page);
  assert.doesNotMatch(await page.locator('.chat-message.assistant').innerText(),/UNSUPPORTED_ANSWER_MUST_NOT_SURVIVE/);
  assert.equal(await page.locator('.candidate').count(),0);
  assert.equal(state.posts.length,1,'Rechecking an empty citation set must never repeat the question or reveal its answer');
 });results.push('A chat reply without citations withholds the answer instead of showing an unverified factual response');
 await scenario({reply:{data_mode:'fixture',answer:'数据结构课安排在2026年12月29日 17:00–18:30。',citations:[],schedule_citations:[{schedule_id:'schedule-course-1',quote:'数据结构课 · 2026-12-29 17:00–18:30'}],suggestions:[],warnings:['答案来自用户手动录入日程，不是邮件或微信群原文。']}},async(page,state)=>{
  await ask(page,'数据结构课是什么时候？');await settled(page);
  const response=await page.locator('.chat-message.assistant').innerText();
  assert.match(response,/2026年12月29日 17:00–18:30/);
  assert.match(response,/来自用户手动录入日程/);
  assert.match(response,/数据结构课 · 2026-12-29 17:00–18:30/);
  assert.equal(state.requests.some(path=>path.startsWith('GET /api/sources/')),false);
 });results.push('Manually entered course answers display schedule provenance without requesting a message source');
 await scenario({replyMode:'real'},async page=>{
  await ask(page);await settled(page);assert.match(await page.locator('.conversation [role=alert]').innerText(),/数据模式/);
  assert.equal((await page.locator('#main').innerText()).includes(answer),false);
 });results.push('Response data mode mismatch blocks display');
 await scenario({suggestions:[suggestion('invented')]},async(page,state)=>{
  await ask(page);await settled(page);assert.match(await page.locator('.candidate').innerText(),/无法核查/);
  assert.equal(await page.locator('[data-muse-plan]').count(),0);
  state.itemRepaired=true;await page.locator('[data-muse-candidate-retry]').click();await settled(page);
  assert.match(await page.locator('.candidate').innerText(),/可核查活动/);
  assert.equal(state.posts.length,1);
 });results.push('Unknown suggested item IDs do not become fabricated cards; detail retry only GETs');
 await scenario({detailMismatch:true},async page=>{
  await ask(page);await settled(page);assert.match(await page.locator('.candidate').innerText(),/ID 不一致/);
  assert.equal((await page.locator('#main').innerText()).includes('WRONG_ITEM_MUST_NOT_RENDER'),false);
  assert.equal(await page.locator('[data-muse-plan]').count(),0);
 });results.push('A detail response for another item never becomes the suggested item');
 await scenario({suggestions:[suggestion('activity',{proposed_start_at:'2026-12-10T19:00:00+08:00',proposed_end_at:'2026-12-10T20:00:00+08:00'})]},async page=>{
  await ask(page);await settled(page);assert.equal(await page.locator('[data-muse-plan]').isDisabled(),true);
  assert.match(await page.locator('.candidate').innerText(),/不会按建议时段保存/);
 });results.push('Proposed times never silently replace the current item interval');
 for(const record of [item('activity',{kind:'learning_task',start_at:null,end_at:null,due_at:'2026-12-11T17:00:00+08:00'}),item('activity',{lifecycle_status:'cancelled'}),item('activity',{end_at:null})])await scenario({record},async page=>{
  await ask(page);await settled(page);
  assert.equal(await page.locator('[data-muse-plan]:enabled').count(),0);
 });results.push('Deadline tasks, cancelled activities and missing intervals cannot be directly accepted');
 await scenario({assistantFailure:503},async(page,state)=>{
  await ask(page,'保留这个问题');await settled(page);
  assert.equal(await page.locator('#chat-input').inputValue(),'保留这个问题');
  assert.match(await page.locator('.conversation [role=alert]').innerText(),/ASSISTANT_FAILURE/);
  assert.equal(state.posts.length,1);state.assistantFailure=null;
  await page.locator('[data-muse-retry]').click();await settled(page);assert.equal(state.posts.length,2);
 });results.push('Assistant failures preserve the question and only an explicit retry repeats POST');
 await scenario({delay:600},async(page,state)=>{
  await ask(page);await page.locator('#muse-api-form').evaluate(form=>{form.requestSubmit();form.requestSubmit();});
  await settled(page);assert.equal(state.posts.length,1);
 });results.push('In-flight submissions cannot duplicate requests');
 await scenario({delay:800},async(page,state)=>{
  await ask(page,'慢请求');await page.waitForFunction(()=>document.querySelector('#muse-api-form button')?.disabled===true);
  await page.locator('[data-page=inbox]').click();await page.waitForSelector('.reader');
  await page.waitForTimeout(1000);assert.equal(await page.locator('.api-muse').count(),0);
  await page.locator('[data-page=muse]').click();await page.waitForSelector('.api-muse');
  assert.equal(await page.locator('#chat-input').inputValue(),'慢请求');assert.equal(state.posts.length,1);
  assert.match(await page.locator('.conversation [role=alert]').innerText(),/停止等待/);
 });results.push('Navigation stops waiting; late results cannot overwrite another page or silently resubmit');
 await scenario({answer:'<img src=x onerror="window.bad=1">',warnings:['<script>window.bad=1</script>']},async page=>{
  await ask(page,'<b>合成问题</b>');await settled(page);
  assert.equal(await page.locator('.api-muse img,.api-muse script,.chat-message b').count(),0);
  assert.equal(await page.evaluate(()=>window.bad),undefined);
 });results.push('Question, answer, warnings and source text never render untrusted HTML');
 await scenario({features:{items:'ready',schedule:'ready',chat:'not_implemented',recommend:'ready'},citations:[]},async(page,state)=>{
  await page.locator('[data-muse-mode=recommend]').click();await ask(page,'推荐可核查活动');await settled(page);
  assert.deepEqual(state.posts[0],{path:'/api/assistant/recommend',body:{query:'推荐可核查活动',window_start:null,window_end:null,max_results:5}});
  assert.equal(state.posts.length,1);state.record.revision=2;
  await page.locator('[data-muse-plan]').click();await page.waitForSelector('#pt-acknowledge');
  assert.equal(state.posts.length,1);assert.equal(await page.locator('[data-pt-action=confirm]').isDisabled(),true);
  state.conflict=true;await page.locator('#pt-acknowledge').check();await page.locator('[data-pt-action=confirm]').click();
  await page.waitForSelector('[data-pt-action=refresh-plan]');assert.equal(state.posts.at(-1).body.item_revision,2);
  assert.equal(await page.locator('#pt-acknowledge').isChecked(),false);
  await page.locator('[data-pt-action=refresh-plan]').click();await page.waitForSelector('#pt-acknowledge');
  await page.locator('#pt-acknowledge').check();await page.locator('[data-pt-action=confirm]').click();
  await page.waitForSelector('.pt-success');assert.equal(state.posts.at(-1).body.item_revision,3);
  assert.deepEqual(state.posts.at(-1).body.reminders,[]);assert.equal(state.entries.length,1);
 });results.push('Recommendation waits for explicit acknowledgement; preview rereads revision and 409 requires reconfirmation');
 await scenario({suggestions:[suggestion('activity',{proposed_start_at:'invalid-date'})]},async page=>{
  await ask(page);await settled(page);assert.match(await page.locator('.conversation [role=alert]').innerText(),/有效事项、时间/);
  assert.equal(await page.locator('.candidate').count(),0);
 });results.push('Malformed suggested intervals are rejected before rendering actionable suggestions');
 await scenario({},async page=>{
  await ask(page);await settled(page);
  for(const theme of ['dark','light']){await page.locator(`[data-theme-choice=${theme}]`).click();await page.waitForTimeout(350);await page.screenshot({path:`checks/artifacts/muse-${theme}-desktop.png`,fullPage:true});}
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.locator('[data-muse-citation]').focus();await page.keyboard.press('Enter');await page.waitForSelector('.muse-source-view mark');
  await page.screenshot({path:'checks/artifacts/muse-light-mobile.png',fullPage:true});
 });results.push('Approved Muse layout supports both themes, 390px source reading and keyboard citation actions');
 await scenario({suggestions:Array.from({length:5},(_,i)=>suggestion('activity-'+i,{reason:'较长的建议说明'.repeat(45)})),itemRepaired:true},async page=>{
  await page.locator('[data-muse-prompt]').click();await settled(page);
  assert.equal(await page.locator('.candidate').count(),5);
  assert.ok(await page.locator('.candidates').evaluate(node=>node.scrollHeight>node.clientHeight));
  for(let index=0;index<4;index++){await ask(page,'合成活动几点开始？');await settled(page);}
  assert.ok(await page.locator('.conversation-content').evaluate(node=>node.scrollHeight>node.clientHeight));
  const box=await page.locator('.composer').boundingBox();assert.ok(box.y+box.height<=1000);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:'checks/artifacts/muse-bounded-desktop.png'});
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:'checks/artifacts/muse-bounded-mobile.png',fullPage:true});
 });results.push('Long conversations and five long candidates scroll independently with a visible composer and mobile stacking');
 await scenario({attachments:[{id:'att-1',name:'合成通知.pdf',mime:'application/pdf',size:1024,status:'parsed_partial',segments:[{location:'第 1 页',method:'ocr',text:quote}],unreadable_locations:['第 2 页']},{id:'att-2',name:'预算外.txt',mime:'text/plain',size:1024,status:'mail_text_limit',segments:[]}]},async page=>{
  await ask(page);await settled(page);await page.locator('[data-muse-citation]').click();
  await page.waitForSelector('.source-attachments');
  assert.match(await page.locator('.source-attachments').innerText(),/部分页面/);
  assert.match(await page.locator('.source-attachments').innerText(),/超过整封邮件附件文字预算，未纳入提取/);
  await page.locator('.source-attachments summary').first().click();
  assert.match(await page.locator('.source-attachments').innerText(),/第 2 页.*未识别/);
  assert.match(await page.locator('.source-attachments').innerText(),/本机识别/);
 });results.push('Attachment page/OCR metadata and unreadable-page status remain visible beside citations');
 const xlsx = {
  id: 'xlsx-synthetic', name: '合成活动.xlsx',
  mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  size: 2048, status: 'parsed',
  segments: [{ location: '工作表 活动表', method: 'text', text: 'A1=' + quote + '\nB1=46000\nC1=42' }],
 };
 await scenario({
  attachments: [xlsx],
  sourceBody: '[附件 合成活动.xlsx / 工作表 活动表]\nA1=' + quote + '\nB1=46000\nC1=42',
 }, async (page, state) => {
  await ask(page);
  await settled(page);
  await page.locator('[data-muse-citation]').click();
  await page.waitForSelector('.muse-source-view .source-body mark');
  assert.equal(await page.locator('.muse-source-view .source-body mark').innerText(), quote);
  await page.locator('.source-attachments summary').click();
  assert.match(await page.locator('.source-attachments').innerText(), /合成活动.xlsx.*已读取/s);
  assert.match(await page.locator('.source-attachments').innerText(), /工作表 活动表/);
  assert.match(await page.locator('.muse-source-view .source-body').innerText(), /B1=46000\s+C1=42/);
  assert.doesNotMatch(await page.locator('.source-attachments').innerText(), /本机识别/);
  assert.deepEqual(state.posts.map(post => post.path), ['/api/assistant/chat']);
 });
 results.push('XLSX worksheet/cell evidence is verified in source body; raw date serial and cached value stay literal without schedule writes');
 await scenario({
  attachments: [{ ...xlsx, status: 'mail_text_limit', segments: [] }],
  sourceBody: '预算外 XLSX 正文未并入此来源。',
 }, async (page, state) => {
  await ask(page);
  await settled(page);
  assert.doesNotMatch(await page.locator('.conversation').innerText(), /依据指定的合成通知/);
  assert.equal(await page.locator('.candidate').count(), 0);
  assert.equal(await page.locator('[data-muse-recheck]').count(), 1);
  await page.locator('[data-muse-citation]').click();
  await page.waitForSelector('.muse-source-view [role=alert]');
  assert.match(await page.locator('.muse-source-view [role=alert]').innerText(), /引文未出现在指定来源/);
  assert.equal(await page.locator('.muse-source-view mark').count(), 0);
  assert.deepEqual(state.posts.map(post => post.path), ['/api/assistant/chat']);
 });
 results.push('XLSX over the whole-mail budget cannot validate an assistant citation from metadata alone');
 await scenario({delay:650},async page=>{
  await ask(page);await page.waitForSelector('.muse-thinking');
  assert.match(await page.locator('.muse-thinking').innerText(),/正在思考/);
  assert.equal(await page.locator('.thinking-dots i').count(),3);
  assert.equal(await page.locator('.thinking-dots i').first().evaluate(node=>getComputedStyle(node).animationName),'muse-thinking');
  await page.screenshot({path:'checks/artifacts/muse-thinking.png'});
  await settled(page);assert.equal(await page.locator('.muse-thinking').count(),0);
  await page.emulateMedia({reducedMotion:'reduce'});
  await ask(page);await page.waitForSelector('.muse-thinking');
  assert.equal(await page.locator('.thinking-dots i').first().evaluate(node=>getComputedStyle(node).animationName),'none');
  await page.locator('nav [data-page=inbox]').click();await page.waitForSelector('.inbox-page');
  assert.equal(await page.locator('.muse-thinking').count(),0);
 });results.push('Muse shows animated pending feedback, stops after completion/navigation and respects reduced motion');
 await writeFile('checks/artifacts/muse-results.json',JSON.stringify({result:'passed',groups:results.length,checks:results,scope:'Controlled synthetic assistant/source/schedule responses; no real model or mailbox'},null,2));
 console.log(JSON.stringify({result:'passed',groups:results.length,checks:results},null,2));
}finally{await browser.close();}
