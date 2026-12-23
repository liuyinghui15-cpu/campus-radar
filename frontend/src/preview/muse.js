import { proposalDiffers, isGreetingReply } from '../assistant';
import {attachmentHTML} from './source-attachments.js';
import {sourceQuoteField,highlightQuote} from './source-quote.js';

/** API Muse reuses the approved conversation/candidate layout; no local answer fallback. */
export function createMuse({api,main,e,icon,heading,canPreview,preview,navigate}){
 const lifetime=new AbortController();
 let active=false,disposed=false,checked=false,checking=false,caps=null,capError='',mode='chat',draft='',busy=false,error='',busyLabel='正在思考';
 let messages=[],candidates=[],lastRequest=null,generation=0,capGeneration=0,sourceGeneration=0,useModel=false;
 let controller=null,capController=null,sourceController=null,source=null;
 const ready=kind=>caps?.features[kind]==='ready';
 const current=token=>!disposed&&active&&token===generation;
 const repaint=()=>{if(active&&!disposed)paint();};
 const timeout=(abort,ms)=>setTimeout(()=>abort.abort(),ms);
 function render(){active=true;paint();if(!checked&&!checking)void check();}
 async function check(){
  if(checking||disposed)return;
  const token=++capGeneration;checking=true;capError='';capController=new AbortController();const abort=capController,timer=timeout(abort,15000);repaint();
  try{const value=await api.capabilitySnapshot(abort.signal);if(disposed||token!==capGeneration)return;caps=value;checked=true;}
  catch(cause){if(disposed||token!==capGeneration)return;caps=null;checked=true;capError=cause.status===404?'当前服务未提供助理能力说明。':cause.name==='AbortError'?'功能检查超时，请重试。':cause.message;}
  finally{clearTimeout(timer);if(!disposed&&token===capGeneration){checking=false;repaint();}}
 }
 function availability(kind){
  if(checking)return '正在检查可用功能…';
  if(capError)return capError;
  return caps?.features[kind]==='unavailable'?'这项助理服务暂不可用，请稍后重试。':'这项助理功能尚未开放。';
 }
 async function verifyCitations(message,signal){
  if(message.kind==='chat'&&isGreetingReply(message.reply))return;
  if(message.kind==='chat'&&!message.reply.citations?.length&&!message.reply.schedule_citations?.length)throw new Error('回复没有提供可核实引文，暂不显示答案。请打开相关原文或重新提问。');
  const sources=new Map();
  for(const citation of message.reply.citations||[]){
   let value=sources.get(citation.source_id);
   if(!value){value=await api.source(citation.source_id,signal);sources.set(citation.source_id,value);}
   if(!sourceQuoteField(value,citation.quote))throw new Error('引文未出现在指定来源中，暂不展示这条回复。');
  }
 }
 async function candidate(suggestion,signal){
  try{
   const item=await api.detail(suggestion.item_id,signal);
   if(item.id!==suggestion.item_id)throw new Error('事项响应与建议 ID 不一致');
   for(const citation of suggestion.citations||[]){
    if(!item.sourceIds.includes(citation.source_id)||!item.evidence.some(row=>row.source_id===citation.source_id&&row.quote===citation.quote))throw new Error('模型引文与当前事项证据不一致');
   }
   return {suggestion,item,error:'',different:proposalDiffers(suggestion,item)};
  }catch(cause){if(signal.aborted)throw cause;return {suggestion,item:null,error:cause.message,different:false};}
 }
 async function submit(text=draft,kind=mode,modelRequested=useModel){
  text=text.trim();if(busy||checking||!ready(kind)||!text||text.length>500)return;
  const token=++generation;controller=new AbortController();const abort=controller,timer=timeout(abort,30000);
  lastRequest={text,kind,modelRequested};busyLabel=kind==='chat'?'正在思考':'正在查找相关事项';busy=true;error='';source=null;sourceGeneration++;sourceController?.abort();candidates=[];
  messages.push({role:'user',text});repaint();
  try{
   const reply=await (kind==='chat'?api.assistantChat(text,abort.signal):api.assistantRecommend(text,abort.signal,modelRequested?'model':'rule'));
   if(!current(token))return;
   if(reply.data_mode!==caps.data_mode)throw new Error('助理回复的数据模式与当前服务不一致，暂不展示结果。');
   busyLabel='正在核查来源';
   const message={role:'assistant',reply,kind,verified:false,error:''};messages.push(message);repaint();
   // A chat answer without any citation is not safe to display as a factual
   // response. The backend must also downgrade an all-citations-rejected
   // answer, but keep this client boundary so a stale/misconfigured backend
   // cannot leak its original answer into the conversation.
   if(kind==='chat'&&!reply.citations?.length&&!reply.schedule_citations?.length&&!isGreetingReply(reply)){
    message.error='回复没有提供可核实引文，暂不显示答案。请打开相关原文或重新提问。';
    candidates=[];repaint();return;
   }
   try{await verifyCitations(message,abort.signal);if(!current(token))return;message.verified=true;}
   catch(cause){if(abort.signal.aborted)throw cause;message.error='来源核查未通过：'+cause.message;}
   if(!message.verified)return;
   busyLabel='正在整理相关事项';repaint();
   const values=await Promise.all(reply.suggestions.map(suggestion=>candidate(suggestion,abort.signal)));
   if(!current(token)||!message.verified)return;candidates=values;
   if(draft.trim()===text)draft='';
  }catch(cause){if(!current(token))return;error=cause.name==='AbortError'?'请求超时，结果未取得。可以明确重试；没有保存安排。':cause.message;for(const message of messages)if(message.reply&&!message.verified&&!message.error)message.error='来源核查未完成，请重新核查。';}
  finally{clearTimeout(timer);if(current(token)){busy=false;repaint();}}
 }
 async function recheck(index){
  if(busy)return;const message=messages[index];if(!message?.reply)return;
  const token=++generation;controller=new AbortController();const abort=controller,timer=timeout(abort,15000);busy=true;busyLabel='正在重新核查来源';message.error='';message.verified=false;repaint();
  try{await verifyCitations(message,abort.signal);if(!current(token))return;message.verified=true;if(messages.at(-1)===message){const values=await Promise.all(message.reply.suggestions.map(suggestion=>candidate(suggestion,abort.signal)));if(current(token)&&message.verified)candidates=values;}}
  catch(cause){if(current(token)){message.verified=false;message.error='来源核查未通过：'+(cause.name==='AbortError'?'读取超时，请重试。':cause.message);}}
  finally{clearTimeout(timer);if(current(token)){busy=false;repaint();}}
 }
 async function openCitation(messageIndex,citationIndex){
  const message=messages[messageIndex],citation=message?.reply?.citations?.[citationIndex];if(!citation)return;
  sourceController?.abort();sourceController=new AbortController();const abort=sourceController,timer=timeout(abort,15000),token=++sourceGeneration;
  source={messageIndex,citationIndex,loading:true,value:null,error:'',quote:citation.quote};repaint();
  try{
   const value=await api.source(citation.source_id,abort.signal);
   if(disposed||!active||token!==sourceGeneration)return;
   if(!sourceQuoteField(value,citation.quote))throw new Error('引文未出现在指定来源中，无法高亮或核查。');
   source.value=value;
  }catch(cause){if(disposed||!active||token!==sourceGeneration)return;source.error=cause.name==='AbortError'?'原文读取超时。':cause.message;message.verified=false;message.error='引用原文暂无法核查，回复需重新核对。';if(messages.at(-1)===message)candidates=[];}
  finally{clearTimeout(timer);if(!disposed&&active&&token===sourceGeneration){source.loading=false;repaint();main.querySelector('[data-muse-close-source]')?.focus({preventScroll:true});}}
 }
 function messageHTML(message,index){
  if(message.role==='user')return `<div class="chat-message user"><span class="message-avatar">Y</span><div><span class="message-author">你</span><p>${e(message.text)}</p></div></div>`;
  const reply=message.reply,body=message.verified?(message.kind==='chat'?reply.answer:reply.suggestions.length?'已整理以下候选，请先核对来源和待确认信息。':'当前没有可核查的推荐事项。'):message.error||'正在核查回复来源…';
  return `<div class="chat-message assistant"><span class="message-avatar">${icon('spark')}</span><div><span class="message-author">Muse<small>${reply.data_mode==='fixture'?'合成演示':'服务回复'}</small></span><p ${message.error?'role="alert"':''}>${e(body)}</p>${message.verified&&message.kind==='chat'&&!reply.citations.length&&!reply.schedule_citations?.length&&!isGreetingReply(reply)?'<p class="quiet-note">此回复没有提供引文，尚不能视为已核实事实。</p>':''}${message.verified&&isGreetingReply(reply)?`<button class="text-link" data-muse-prompt="查看值得关注的事项" ${busy||checking||!ready('recommend')?'disabled':''}>查看推荐事项</button>`:''}${reply.warnings.map(warning=>`<p class="muse-warning">${e(warning)}</p>`).join('')}${(reply.citations||[]).map((citation,i)=>`<button class="chat-citation" data-muse-citation="${index}" data-citation-index="${i}">${icon('link')} 来源 ${i+1}</button>`).join('')}${(reply.schedule_citations||[]).map(citation=>`<span class="chat-citation schedule-citation">日程 · ${e(citation.quote)}</span>`).join('')}${message.error?`<button class="text-link" data-muse-recheck="${index}" ${busy?'disabled':''}>重新核查来源</button>${message.kind==='chat'&&!reply.citations?.length&&!reply.schedule_citations?.length?`<p class="quiet-note">问答请带上事项名称；查看多个事项可使用推荐。</p><button class="text-link" data-muse-prompt="查看值得关注的事项" ${busy||checking||!ready('recommend')?'disabled':''}>查看推荐事项</button>`:''}`:''}</div></div>`;
 }
 function candidateHTML(value,index){
  const {item,suggestion,different}=value;
  if(!item)return `<article class="candidate"><h3>建议事项暂无法核查</h3><p role="alert">${e(value.error)}</p><button class="text-link" data-muse-candidate-retry="${index}" ${busy?'disabled':''}>重新读取事项</button></article>`;
  const reasons=[...suggestion.review_reasons,...item.review,...(item.matchReasons||[])];
  if(item.timeConflict==='unknown')reasons.push('时间冲突未知，不能视为无冲突');
  if(item.timeConflict==='conflict')reasons.push('已发现时间重叠，需核对个人安排');
  if(item.eligibilityStatus==='unknown')reasons.push('资格背景未知，需核对参加条件');
  if(item.eligibilityStatus==='ineligible')reasons.push('现有分析提示资格不符合，请核对原文');
  if(item.lifecycle!=='active')reasons.push('事项已取消、结束或状态未知，不可直接确认');
  if(different)reasons.push('建议时段与最新事项时间不同，请先查看详情；不会按建议时段保存。');
  if(item.rawKind==='learning_task')reasons.push('任务截止不代表工作时段，当前不会自动安排。');
  return `<article class="candidate"><span class="tag">${e(item.category)} · ${e(item.date)}</span><h3>${e(item.title)}</h3>${suggestion.reason.length>100?`<details class="candidate-context"><summary>${e(suggestion.reason.slice(0,70))}…</summary><p>${e(suggestion.reason)}</p></details>`:`<p>${e(suggestion.reason)}</p>`}<p>${e(item.time|| (item.due?'截止 '+item.due:'时间待确认'))}<br>${e(item.venue||'地点待确认')}</p>${reasons.length?`<div class="candidate-warning">${icon('circle')}<p>${[...new Set(reasons)].map(e).join('<br>')}</p></div>`:''}<button class="text-link" data-muse-detail="${index}">查看来源与详情 ↗</button>${item.rawKind==='activity'?`<button class="primary" data-muse-plan="${index}" ${!busy&&!different&&canPreview(item)?'':'disabled'}>预览安排 ${icon('arrow')}</button>`:''}</article>`;
 }
 function sourceHTML(){
  const value=source.value;
  const field=value?sourceQuoteField(value,source.quote):null;
  return `<section class="muse-source-view" aria-label="助理引文原文"><div class="section-top"><h2 class="section-label">${icon('document')} 来源原文</h2><button class="text-link" data-muse-close-source aria-label="关闭助理原文">×</button></div>${source.loading?'<p class="quiet-note" role="status">正在读取原文…</p>':source.error?`<p class="muse-warning" role="alert">${e(source.error)}</p><button class="text-link" data-muse-source-retry>重试原文</button>`:value?`<div class="source-kind">${e(value.type)}</div><h3>${highlightQuote(value.subject,field==='subject'?source.quote:'',e)}</h3><p class="source-date">${e(value.label)}<br>${e(value.sent)}</p>${attachmentHTML(value,e)}<div class="source-body">${highlightQuote(value.body,field==='body'?source.quote:'',e)}</div>`:''}</section>`;
 }
 function paint(){
  const scroll=main.querySelector('.conversation-content'),oldScroll=scroll?.scrollTop||0,atBottom=!scroll||scroll.scrollHeight-scroll.clientHeight-oldScroll<60;
  const sideScroll=main.querySelector('.candidates')?.scrollTop||0;
  const input=main.querySelector('#chat-input'),focused=document.activeElement===input,position=input?.selectionStart;
  const enabled=ready(mode)&&!checking;
  main.innerHTML=`<section class="page muse-page api-muse">${heading('Muse')}<div class="muse-layout"><section class="conversation" aria-label="助理对话"><div class="conversation-content">${messages.length?messages.map(messageHTML).join(''):`<div class="muse-intro"><span class="muse-symbol">${icon('spark')}</span><h2 class="muse-greeting">想了解校园里的什么？</h2><p class="muse-description">从你的来信和课表出发，一起理清下一步。</p><div class="prompt-list"><button data-muse-prompt="查看值得关注的事项" ${ready('recommend')&&!checking?'':'disabled'}>${icon('calendar')}<span>查看值得关注的事项</span>${icon('arrow')}</button></div></div>`}${busy?`<div class="muse-thinking" role="status" aria-live="polite"><span class="message-avatar" aria-hidden="true">${icon('spark')}</span><span>${e(busyLabel)}</span><span class="thinking-dots" aria-hidden="true"><i></i><i></i><i></i></span></div>`:''}${error?`<p class="muse-warning" role="alert">${e(error)}</p><button class="text-link" data-muse-retry ${busy||!ready(lastRequest?.kind)?'disabled':''}>重试上个问题</button>`:''}</div><div class="composer"><div class="muse-modes" role="group" aria-label="助理功能"><button class="text-link" data-muse-mode="chat" aria-pressed="${mode==='chat'}" ${busy?'disabled':''}>问答</button><button class="text-link" data-muse-mode="recommend" aria-pressed="${mode==='recommend'}" ${busy?'disabled':''}>推荐</button></div>${mode==='recommend'?`<label class="quiet-note"><input type="checkbox" data-muse-model ${useModel?'checked':''} ${busy||!enabled?'disabled':''}> 使用模型重排（发送查询、候选事项标识和标题、规则理由、待核对项及已验证引文）</label>`:''}${!enabled?`<p class="quiet-note" role="${capError?'alert':'status'}">${e(availability(mode))}</p><button class="text-link" data-muse-check ${checking?'disabled':''}>重新检查</button>`:''}<form class="chat-form" id="muse-api-form"><label class="sr-only" for="chat-input">向助理提问</label><input id="chat-input" placeholder="${mode==='chat'?'输入事项名称和问题…':'输入关注方向，查看候选事项…'}" autocomplete="off" required maxlength="500" value="${e(draft)}" ${enabled?'':'disabled'}><button type="submit" aria-label="发送问题" ${enabled&&!busy?'':'disabled'}>↑</button></form><p class="assistant-mode">${mode==='chat'?'问答需要明确的事项名称。':'推荐按相关性排序，时间和条件请核对候选详情。'} ${caps?.data_mode==='fixture'?'合成演示数据。':'回复以当前服务提供的来源为准。'} 建议不会自动保存、报名或发送提醒。</p></div></section><aside class="candidates" aria-label="建议与依据">${source?sourceHTML():`<h2 class="section-label">${icon('document')} 相关事项</h2>${candidates.length?candidates.map(candidateHTML).join(''):'<div class="candidate-placeholder"><p>相关的来信会显示在这里</p><span>包含时间、来源与待确认信息</span></div>'}`}</aside></div></section>`;
  const nextScroll=main.querySelector('.conversation-content');if(nextScroll)nextScroll.scrollTop=atBottom?nextScroll.scrollHeight:oldScroll;
  const nextSide=main.querySelector('.candidates');if(nextSide)nextSide.scrollTop=sideScroll;
  if(focused){const next=main.querySelector('#chat-input');next?.focus({preventScroll:true});try{next?.setSelectionRange(position,position);}catch{}}
 }
 main.addEventListener('input',event=>{if(event.target.id==='chat-input')draft=event.target.value;if(event.target.hasAttribute('data-muse-model')&&!busy)useModel=event.target.checked;},{signal:lifetime.signal});
 main.addEventListener('submit',event=>{if(event.target.id==='muse-api-form'){event.preventDefault();void submit();}},{signal:lifetime.signal});
 main.addEventListener('click',async event=>{
  const target=event.target.closest('button');if(!target)return;
  if(target.hasAttribute('data-muse-mode')&&!busy){mode=target.dataset.museMode;repaint();}
  else if(target.hasAttribute('data-muse-check'))void check();
  else if(target.hasAttribute('data-muse-prompt')){mode='recommend';draft=target.dataset.musePrompt;void submit(draft,'recommend');}
  else if(target.hasAttribute('data-muse-retry')&&lastRequest)void submit(lastRequest.text,lastRequest.kind,lastRequest.modelRequested);
  else if(target.hasAttribute('data-muse-recheck'))void recheck(Number(target.dataset.museRecheck));
  else if(target.hasAttribute('data-muse-citation'))void openCitation(Number(target.dataset.museCitation),Number(target.dataset.citationIndex));
  else if(target.hasAttribute('data-muse-source-retry')&&source)void openCitation(source.messageIndex,source.citationIndex);
  else if(target.hasAttribute('data-muse-close-source')){const old=source;sourceGeneration++;sourceController?.abort();source=null;repaint();main.querySelector(`[data-muse-citation="${old.messageIndex}"][data-citation-index="${old.citationIndex}"]`)?.focus({preventScroll:true});}
  else if(target.hasAttribute('data-muse-detail')){const item=candidates[Number(target.dataset.museDetail)]?.item;if(item)navigate('#inbox/'+encodeURIComponent(item.id));}
  else if(target.hasAttribute('data-muse-plan')){const value=candidates[Number(target.dataset.musePlan)];if(value?.item&&!value.different&&!busy&&canPreview(value.item))void preview(value.item.id);}
  else if(target.hasAttribute('data-muse-candidate-retry')&&!busy){const index=Number(target.dataset.museCandidateRetry),value=candidates[index];if(!value)return;const token=++generation;controller=new AbortController();const abort=controller,timer=timeout(abort,15000);busy=true;busyLabel='正在读取事项';repaint();try{const next=await candidate(value.suggestion,abort.signal);if(current(token))candidates[index]=next;}catch(cause){if(current(token))error=cause.message;}finally{clearTimeout(timer);if(current(token)){busy=false;repaint();}}}
 },{signal:lifetime.signal});
 function leave(){
  if(!active)return;active=false;generation++;capGeneration++;sourceGeneration++;controller?.abort();capController?.abort();sourceController?.abort();
  if(busy){error='已停止等待上次结果；没有保存安排。';busy=false;}checking=false;if(source?.loading)source=null;
  for(const message of messages)if(message.reply&&!message.verified&&!message.error)message.error='来源核查已停止，请重新核查。';
 }
 return {render,leave,dispose(){leave();disposed=true;lifetime.abort();}};
}
