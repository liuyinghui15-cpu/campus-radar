import {items,sources,course,findItem,escapeHTML as e} from './data.js';
import {initGallery} from './gallery.js';
import {GREETING_ANSWER} from '../assistant';
import {attachmentHTML} from './source-attachments.js';
import {api,apiMode,currentReadEndpoint} from '../api';
import {resolveSourceId} from '../source-selection';
import {sourceQuoteField,highlightQuote} from './source-quote.js';
import {createPersonalTime} from './personal-time.js';
import {createAccountSettings} from './account-settings.js';
import {createLocalSources} from './local-sources.js';
import {createAutoSources} from './auto-sources.js';
import {createConnectionSettings} from './connection-settings.js';
import {createPushSettings} from './push-settings.js';
import {createMuse} from './muse.js';
import {createToday} from './today.js';
import {createInboxTools} from './inbox-tools.js';
import './inbox-tools.css';
import {createMessageCenter} from './message-center.js';
import {createScheduleReview} from './schedule-review.js';
import {createReminderControls} from './reminder-controls.js';
import {UserStatusStore,userStatusLabels,userStatusLabel,isUserStatus} from '../user-status';

// Preserve the approved preview renderer; only lifecycle and API transport are adapted.
export function mountApprovedPreview(){
const lifecycle = new AbortController();
let disposed=false,requestVersion=0,searchTimer=0,pollTimer=0,snapshot=null,apiLoading=apiMode,apiError='',capabilities=null;
let detailItem=null,detailLoading=false,detailError='',detailVersion=0,sourceVersion=0,sourceLoading=false,sourceError='',sourceWarning='',activeSource='',sourceSelection=null;
let changeDecisionState={candidateId:null,action:null,ack:false,busy:false,error:'',uncertain:false,result:null,snapshot:null};
if(apiMode){items.splice(0);for(const key of Object.keys(sources))delete sources[key];}
function paintInbox(){
 if(disposed||state.page!=='inbox')return;
 const search=document.querySelector('#inbox-search'),focused=document.activeElement===search,position=search?.selectionStart;
 const active=document.activeElement;
 let focusSelector=active?.id?'#'+CSS.escape(active.id):null;
 if(!focusSelector&&active?.closest('.inbox-page'))for(const attr of ['data-inbox-select','data-bulk-status','data-item','data-source-close','data-status-action','data-source-id','data-evidence','data-change-ack','data-change-action','data-change-submit','data-change-back','data-change-refresh','data-change-replay'])if(active.hasAttribute(attr)){focusSelector=`[${attr}="${CSS.escape(active.getAttribute(attr))}"]`;break;}
 renderInbox();
 if(focused){const next=document.querySelector('#inbox-search');next?.focus({preventScroll:true});try{next?.setSelectionRange(position,position);}catch{}}
 else if(focusSelector){const next=document.querySelector(focusSelector);if(next&&!next.disabled)next.focus({preventScroll:true});}
}
async function loadApi(){
 const version=++requestVersion,statusEpoch=userStatuses.epoch();apiLoading=true;apiError='';detailVersion++;sourceVersion++;state.sourceOpen=false;detailItem=null;detailError='';detailLoading=false;
 if(state.page==='inbox')paintInbox();else render();
 try{
  capabilities=await api.capabilities();
  const [result,status]=await Promise.all([api.list(state.query),api.syncStatus()]);
  if(disposed||version!==requestVersion)return;
  items.splice(0,items.length,...result.items.map(item=>userStatuses.ingest(item,statusEpoch)));Object.assign(sources,result.sources);snapshot=status;
  for(const key of Object.keys(state.statuses))delete state.statuses[key];
  for(const item of items)state.statuses[item.id]=userStatusLabel(item.userStatus);
 }catch(error){if(disposed||version!==requestVersion)return;apiError=error.message;items.splice(0);}
 finally{
  if(!disposed&&version===requestVersion){
   apiLoading=false;if(state.page==='inbox')paintInbox();else render();
   if(state.page==='inbox'&&!apiError){
    const routeId=!state.query&&location.hash.startsWith('#inbox/')?decodeURIComponent(location.hash.slice(7)):null;
    const first=filteredItems()[0];
    if(routeId||first)void loadDetail(routeId||first.id);
   }
  }
 }
}
async function loadDetail(id,focusStatus=false){
 const version=++detailVersion,statusEpoch=userStatuses.epoch();sourceVersion++;state.selected=id;state.sourceOpen=false;detailItem=null;detailLoading=true;detailError='';sourceError='';
 paintInbox();
 try{
  const item=await api.detail(id);
  if(disposed||version!==detailVersion)return;
  for(const sourceId of item.sourceIds||[])if(!sources[sourceId])sources[sourceId]={label:'来源待载入',type:'未知',subject:'',sent:'发送时间未知',body:''};
  if(item.source){try{const source=await api.source(item.source);if(disposed||version!==detailVersion)return;sources[item.source]=source;}catch(error){if(disposed||version!==detailVersion)return;sourceError=error.message;}}
  if(disposed||version!==detailVersion)return;
  const current=userStatuses.ingest(item,statusEpoch);
  const index=items.findIndex(value=>value.id===id);if(index>=0)items[index]=current;
  detailItem=current;state.statuses[id]=userStatusLabel(current.userStatus);
  if(index>=0&&state.statusFilter!=='全部状态'&&!filteredItems().some(item=>item.id===id)){refreshApiSelection(focusStatus);return;}
 }catch(error){if(disposed||version!==detailVersion)return;detailError=error.message;}
 finally{if(!disposed&&version===detailVersion){detailLoading=false;paintInbox();if(focusStatus&&state.page==='inbox')document.querySelector('#user-status:not(:disabled)')?.focus({preventScroll:true});}}
}
function refreshApiSelection(focusStatus=false){
 if(!apiMode)return;
 const first=filteredItems()[0];detailItem=null;detailVersion++;state.sourceOpen=false;
 sourceVersion++;
 if(first){if(state.page==='inbox')history.replaceState(null,'',state.mobileDetail?'#inbox/'+encodeURIComponent(first.id):'#inbox');void loadDetail(first.id,focusStatus);}
 else{state.selected=null;state.mobileDetail=false;detailLoading=false;if(state.page==='inbox')history.replaceState(null,'','#inbox');paintInbox();document.querySelector('#status-filter')?.focus({preventScroll:true});}
}
function canSaveUserStatus(){return apiMode&&Boolean(capabilities)&&currentReadEndpoint()==='items'&&!apiLoading&&!apiError;}
function userStatusControl(item){
 const value=userStatuses.view(item.id),busy=['saving','verifying'].includes(value.phase);
 const disabled=!canSaveUserStatus()||!isUserStatus(value.status)||value.blocked||busy||value.phase==='uncertain';
 return `<select class="status-control" id="user-status" aria-label="个人状态" aria-describedby="user-status-feedback" ${disabled?'disabled':''} title="个人处理进度">${!isUserStatus(value.status)?'<option value="" selected>未知状态</option>':''}${Object.entries(userStatusLabels).map(([status,label])=>`<option value="${status}" ${value.status===status?'selected':''}>${label}</option>`).join('')}</select>`;
}
function userStatusFeedback(item){
 const value=userStatuses.view(item.id),busy=['saving','verifying'].includes(value.phase),allowed=canSaveUserStatus();
 const message=!allowed?'当前视图仅支持读取个人状态。':value.message||(!isUserStatus(value.status)?'个人状态尚无法识别，请重新读取。':'');
 const action=(name,text)=>`<button class="text-link" data-status-action="${name}" data-status-id="${e(item.id)}">${text}</button>`;
 return `<div class="api-status-feedback" id="user-status-feedback" role="${['error','uncertain'].includes(value.phase)?'alert':'status'}" aria-live="polite">${e(message)}${allowed&&!busy?`${value.phase==='error'&&!value.blocked&&value.intent?action('retry','重试保存为'+userStatusLabel(value.intent)):''}${value.phase!=='idle'||!isUserStatus(value.status)?action('verify','重新读取状态'):''}`:''}</div>`;
}
function onUserStatusChanged(id,value){
 const label=userStatusLabel(value.status),changed=state.statuses[id]!==label;
 state.statuses[id]=label;for(const item of items)if(item.id===id)item.userStatus=value.status??undefined;
 if(detailItem?.id===id)detailItem.userStatus=value.status??undefined;
 today.statusChanged();
 if(disposed||state.page!=='inbox')return;
 if(changed&&state.selected===id&&!filteredItems().some(item=>item.id===id)){refreshApiSelection(true);return;}
 const restore=state.selected===id&&(document.activeElement===document.body||document.activeElement?.id==='user-status');
 paintInbox();if(restore&&value.phase!=='saving'&&value.phase!=='verifying')document.querySelector('#user-status:not(:disabled)')?.focus({preventScroll:true});
}
async function openApiSource(selection,force=false){
 if(!detailItem||!selection)return;
 const sourceId=resolveSourceId(detailItem,selection),version=++sourceVersion;
 const quote=selection.kind==='evidence'?selection.evidence.quote:'';
 sourceSelection=selection;
 state.quote=quote;state.sourceOpen=true;activeSource=sourceId||'';sourceError='';sourceWarning='';sourceLoading=true;paintInbox();
 if(sourceId===null){
  sourceLoading=false;sourceError=selection.kind==='evidence'?'引文来源不明确，无法核查；可关闭此栏后自行选择关联原文。':'未提供可核查的关联来源。';paintInbox();
  requestAnimationFrame(()=>document.querySelector('[data-source-close]')?.focus({preventScroll:true}));return;
 }
 try{
  if(force||!sources[sourceId]?.body)sources[sourceId]=await api.source(sourceId);
  if(disposed||version!==sourceVersion)return;
  if(quote&&!sourceQuoteField(sources[sourceId],quote))sourceWarning='该引文未出现在此来源的标题或正文中，请核对提取结果。';
 }catch(error){if(disposed||version!==sourceVersion)return;sourceError=error.message;}
 finally{if(!disposed&&version===sourceVersion){sourceLoading=false;paintInbox();requestAnimationFrame(()=>{document.querySelector('[data-source-close]')?.focus({preventScroll:true});document.querySelector('.source-panel mark')?.scrollIntoView({block:'nearest'});});}}
}
function apiSourceHTML(){
 const source=sources[activeSource];
 const field=source?sourceQuoteField(source,state.quote):null;
 const body=sourceLoading?'<div class="empty" role="status">正在读取来源…</div>':sourceError?`<div class="empty" role="alert"><p>${e(sourceError)}</p>${activeSource?'<button class="text-link" data-source-retry>重试来源 ↗</button>':''}</div>`:source?`<div class="source-kind">${e(source.type)} <span>· ${snapshot?.mode==='fixture'?'API 合成资料':'API 来源'}</span></div><h3>${highlightQuote(source.subject,field==='subject'?state.quote:'',e)}</h3><p class="source-date">${e(source.label)}<br>${e(source.sent)}</p>${attachmentHTML(source,e)}<div class="source-body">${highlightQuote(source.body,field==='body'?state.quote:'',e)}</div><p class="source-info">${e(sourceWarning||'引文按对应来源核查')}</p>`:'';
 return `<aside class="source-panel" aria-label="来源原文"><div class="source-panel-top"><span>${icon('document')} 来源原文</span><button class="close-source" data-source-close aria-label="关闭原文">×</button></div><div class="source-content">${body}</div></aside>`;
}
function changeDecisionHTML(item){
 const candidate=item.changeDecisionCandidate,state=changeDecisionState;
 if(!candidate)return '';
 const title=candidate.change_type==='cancellation'?'事项取消候选':'事项更新候选';
 const impacts=candidate.impact_preview;
 const ids=(label,values)=>values.length?`<p>${label}：${values.map(id=>`<code>${e(id)}</code>`).join('、')}</p>`:'';
 if(candidate.status!=='pending')return `<section class="change-candidate review-note" aria-label="变更处理结果"><div><span class="review-title">${candidate.status==='accepted'?'已接受':candidate.status==='rejected'?'已拒绝':'候选已失效'}${title}</span><p>候选状态：${e(candidate.status)}。个人日程及提醒以当前读取结果为准。</p>${candidate.status==='accepted'&&candidate.change_type==='cancellation'&&state.result&&state.candidateId===candidate.id?`<p>已取消 ${state.result.results.schedule_ids_cancelled.length} 项日程、${state.result.results.reminder_ids_cancelled.length} 条待处理提醒。</p>`:''}</div></section>`;
 const blocked=!candidate.acceptable?'当前候选不满足安全接受条件，仍可拒绝。':'';
 const preview=impacts?`<p>接受后将取消 ${impacts.schedule_count} 项关联日程、${impacts.reminder_count} 条待处理或失败提醒。</p>${ids('日程',impacts.schedule_ids)}${ids('提醒',impacts.reminder_ids)}`:'';
 const reasons=candidate.reasons.map(reason=>`<p>${e(reason)}</p>`).join('');
 const active=state.candidateId===candidate.id;
 if(active&&state.uncertain)return `<section class="change-candidate review-note" aria-label="变更结果待核查"><div><span class="review-title">操作结果暂无法确认</span><p>${e(state.error||'请核查服务端是否已处理。不会自动重复提交。')}</p><div class="message-actions"><button class="secondary" data-change-refresh>重新读取状态</button><button class="text-link" data-change-replay ${state.busy?'disabled':''}>用相同决策核查结果</button></div></div></section>`;
 if(active&&state.action)return `<section class="change-candidate review-note" aria-label="确认变更决策"><div><span class="review-title">${state.action==='accept'?'确认接受':'确认拒绝'}${title}</span>${reasons}<p>候选关联事项：${candidate.related_item_ids.map(id=>`<code>${e(id)}</code>`).join('、')||'未提供'}</p>${state.action==='accept'?preview:''}${state.action==='accept'&&candidate.change_type==='update'?'<p>通知内容将合并到唯一匹配事项；来源依据会重置，已确认日程不会自动修改。</p>':''}${state.action==='accept'&&candidate.change_type==='cancellation'?'<p>确认后将取消上述日程及提醒；已提交或处理中提醒保留。</p>':''}<label class="change-decision-ack"><input type="checkbox" data-change-ack ${state.ack?'checked':''} ${state.busy?'disabled':''}>我已核对变更原文与影响，并确认${state.action==='accept'?'接受':'拒绝'}。</label>${state.error?`<p role="alert">${e(state.error)}</p>`:''}<div class="message-actions"><button class="primary" data-change-submit ${!state.ack||state.busy?'disabled':''}>${state.busy?'正在核查并提交…':'确认'+(state.action==='accept'?'接受':'拒绝')}</button><button class="text-link" data-change-back ${state.busy?'disabled':''}>返回</button></div></div></section>`;
 return `<section class="change-candidate review-note" aria-label="待确认变更"><div><span class="review-title">${title}</span><p>这是待确认信息，不代表目标事项、个人日程或提醒已经更新。</p>${reasons}<p>候选关联事项：${candidate.related_item_ids.map(id=>`<code>${e(id)}</code>`).join('、')||'未提供'}。请核对原文；系统不会按同名事项猜测。</p>${blocked}<div class="message-actions"><button class="primary" data-change-action="accept" ${!candidate.acceptable?'disabled':''}>预览并接受</button><button class="secondary" data-change-action="reject">拒绝候选</button></div>${active&&state.error?`<p role="alert">${e(state.error)}</p>`:''}</div></section>`;
}
function apiDetailHTML(item){
 const task=item.rawKind==='learning_task',activity=item.rawKind==='activity';
 const firstLabel=task?'提交截止':item.rawKind==='teaching_change'?'教学安排时间':activity?'活动时间':'事项时间';
 const firstValue=task?(item.due||'截止时间待确认'):(item.start?`${item.date} ${item.time||''}`:'开始时间待确认');
 const lifecycleLabel=({active:'有效',scheduled:'有效',cancelled:'已取消',ended:'已结束',unknown:'状态未知'})[item.lifecycle]||'状态未知';
 const reviewTitle=item.lifecycle==='cancelled'?'事项已取消':item.lifecycle==='ended'?'事项已结束':item.conflict?'时间冲突，需要核对':item.reviewStatus==='needs_review'?'还有信息需要确认':'提取已整理，个人匹配需单独核查';
 const reasons=[...new Set([...item.review,...(item.matchReasons||[])])];
 if(item.timeConflict==='unknown')reasons.push('时间冲突未知，不能视为无冲突');
 if(item.eligibilityStatus==='unknown')reasons.push('资格背景未知，需自行核对');
 if(item.eligibilityStatus==='ineligible')reasons.push('现有分析提示资格不符合，请核对个人资料与原文条件');
 let externalUrl=null;try{const url=new URL(item.actionUrl);if(['http:','https:'].includes(url.protocol))externalUrl=url.href;}catch{}
 const change=item.changeCandidate;
 const changeHTML=!item.changeDecisionCandidate&&(change||item.changeWarning)?`<section class="change-candidate review-note" aria-label="待确认变更">${icon('circle')}<div><span class="review-title">${change?(change.change_type==='cancellation'?'发现可能的取消通知':'发现可能的安排变更'):'变更信息暂无法核查'}</span><p>这是待确认信息，不代表原事项或个人日程已经更新。</p>${change?change.reasons.map(reason=>`<p>${e(reason)}</p>`).join(''):''}<p>${change?.related_item_ids.length?'服务提供了关联候选，仍需核对原文和具体场次。':'关联目标尚未确认，不能按同名事项猜测。'}</p><p>候选决策信息暂不可用，请核查原文，系统未更改事项、日程或提醒。</p></div></section>`:'';
 const source=sources[item.source]||sources[''];
 const facts=[[firstLabel,firstValue],['地点',item.venue||'原文未提供'],[activity?'报名截止':task?'提交入口':'截止时间',task?(externalUrl?'原文提供入口':'原文未提供'):(item.due||'原文未提供')],[activity?'参加条件':'适用条件',item.eligibility||'尚未明确']];
 return `<div class="detail-toolbar"><button class="mobile-back" data-list-back>← 返回列表</button><span class="toolbar-folder">${icon('inbox')}<span>全部来信</span><span class="toolbar-slash">/</span>${e(item.category)}</span><label><span class="sr-only">个人状态</span>${userStatusControl(item)}</label></div>${userStatusFeedback(item)}<div class="detail-content"><div class="document-sender"><span class="sender-avatar">${source.type==='邮箱'?'通':'校'}</span><div><strong>${e(source.label)}</strong><span>${e(source.sent)} <i>·</i> ${snapshot?.mode==='fixture'?'API 合成资料':'API 来源'}</span></div></div><h2>${e(item.title)}</h2><p class="detail-intro">${e(item.summary)}</p>${changeHTML}${changeDecisionHTML(item)}<section class="extracted-section"><div class="section-top"><h3>事项信息</h3><span>${icon('spark')} ${item.reviewStatus==='needs_review'?'待核对':item.reviewStatus==='ready'?'已整理':'核对状态未知'}</span></div><div class="detail-facts">${facts.map(([label,value],i)=>`<dl class="fact"><dt>${icon(['calendar','document','circle','check'][i])}${label}</dt><dd>${e(value)}</dd></dl>`).join('')}</div></section><div class="review-note">${icon('circle')}<div><span class="review-title">${reviewTitle}</span>${reasons.map(reason=>`<p>${e(reason)}</p>`).join('')}</div></div><section class="evidence-section"><div class="evidence-heading"><h3>来源依据</h3><span>查看原文 ${icon('arrow')}</span></div>${item.evidence.map((evidence,index)=>`<button class="evidence" data-evidence="${index}" type="button"><span class="field-label">${e(evidence.field)}</span><q>${e(evidence.quote)}</q><span class="arrow">↗</span></button>`).join('')}${!item.evidence.length?'<p class="quiet-note">未提供提取引文，请核查完整原文。</p>':''}</section><div class="detail-actions">${externalUrl?`<a class="secondary" href="${e(externalUrl)}" target="_blank" rel="noopener noreferrer">打开原入口 ↗</a>`:'<button class="secondary" disabled>没有可用入口</button>'}<button class="primary" data-plan="${e(item.id)}" ${personalTime.canPreview(item)?'':'disabled'}>预览安排 ${icon('arrow')}</button><button class="secondary" data-reminder-settings="${e(item.id)}" ${capabilities?.features.notifications==='ready'&&currentReadEndpoint()==='items'?'':'disabled'}>提醒设置</button><button class="secondary" data-source title="打开主来源">${icon('link')} 主来源原文</button></div>${item.sourceIds.length>1?`<div class="detail-footnote">关联来源：${item.sourceIds.map((id,index)=>`<button class="text-link" data-source-id="${e(id)}">原文 ${index+1}</button>`).join(' · ')}</div>`:''}<p class="detail-footnote">个人状态仅表示处理进度，关注不等于报名，完成不代表学校已认可提交。<br>版本 ${item.revision??'未知'} · ${e(lifecycleLabel)} · ${capabilities?.features.schedule==='ready'?'安排和提醒需分别确认；打开入口不代表报名。':'日程保存、报名与提醒尚未开放。'}</p></div>`;
}
async function syncApi(){
 if(snapshot?.status==='running')return;
 try{await api.sync();snapshot=await api.syncStatus();render();pollSync();}
 catch(error){apiError=error.message;render();}
}
function beginChangeDecision(action){
 const candidate=detailItem?.changeDecisionCandidate;if(!candidate||candidate.status!=='pending'||(action==='accept'&&!candidate.acceptable))return;
 changeDecisionState={candidateId:candidate.id,action,ack:false,busy:false,error:'',uncertain:false,result:null,snapshot:null};paintInbox();
 document.querySelector('[data-change-ack]')?.focus({preventScroll:true});
}
async function runChangeDecision(replay=false){
 const state=changeDecisionState,snapshot=state.snapshot;
 if(state.busy||(!replay&&(!state.ack||!state.action||!detailItem)))return;
 let requestDispatched=false;
 state.busy=true;state.error='';paintInbox();
 try{
  let item,candidate,action;
  if(replay){if(!snapshot)throw new Error('缺少原始决策信息，无法安全核查');({item,candidate,action}=snapshot);}
  else{
   const current=detailItem,latest=await api.detail(current.id),fresh=latest.changeDecisionCandidate;
   const shown=current.changeDecisionCandidate;
   if(latest.revision!==current.revision||!fresh||fresh.id!==shown?.id||fresh.status!=='pending'||
     fresh.change_type!==shown?.change_type||JSON.stringify(fresh.related_item_ids)!==JSON.stringify(shown.related_item_ids)||
     JSON.stringify(fresh.reasons)!==JSON.stringify(shown.reasons)||fresh.acceptable!==shown?.acceptable||fresh.impact_token!==shown?.impact_token){
    changeDecisionState={candidateId:fresh?.id||current.changeDecisionCandidate?.id,action:null,ack:false,busy:false,error:'候选或影响对象已变化，已重新读取；请重新核对后操作。',uncertain:false,result:null,snapshot:null};
    await loadDetail(current.id);paintInbox();return;
   }
   item=latest;candidate=fresh;action=state.action;
   state.snapshot={item,candidate,action};
  }
  requestDispatched=true;
  const result=await api.decideChange(item.id,item.revision,candidate,action);
  if(result.results.merged_into){
   changeDecisionState={candidateId:candidate.id,action:null,ack:false,busy:false,error:'',uncertain:false,result,snapshot:null};
   navigate(`#inbox/${encodeURIComponent(result.results.merged_into)}`);void loadApi();return;
  }
  changeDecisionState={candidateId:candidate.id,action:null,ack:false,busy:false,error:'',uncertain:false,result,snapshot:null};
  await loadDetail(item.id);paintInbox();
 }catch(error){
  const status=Number.isInteger(error?.status)?error.status:0;
  if(!requestDispatched){
   changeDecisionState={...changeDecisionState,busy:false,ack:false,error:`提交前重读失败，决策尚未发送：${error?.message||'读取失败'}。请重新读取并核对后再确认。`,uncertain:false,snapshot:null};paintInbox();
  }else if(status===409){
   const old=changeDecisionState;changeDecisionState={...old,action:null,ack:false,busy:false,error:error.message||'候选已变化，请重新核对。',uncertain:false,snapshot:null};
   const id=detailItem?.id;if(id)await loadDetail(id);paintInbox();
  }else if(!status||status>=500){
   changeDecisionState={...changeDecisionState,busy:false,error:error?.message||'网络中断，服务端结果未知。',uncertain:true};paintInbox();
  }else{
   changeDecisionState={...changeDecisionState,busy:false,error:error?.message||'决策未完成，请核对后重试。',uncertain:false};paintInbox();
  }
 }
}
function pollSync(){
 clearTimeout(pollTimer);if(disposed||snapshot?.status!=='running')return;
 pollTimer=setTimeout(async()=>{try{snapshot=await api.syncStatus();if(disposed)return;if(snapshot.status==='running'){render();pollSync();}else if(snapshot.status==='failed'){apiError=snapshot.error?.message||'同步失败';render();}else await loadApi();}catch(error){if(!disposed){apiError=error.message;render();}}},1000);
}
function apiUnavailable(){
 const title=({today:'今日',calendar:'日程',muse:'Muse',settings:'设置'})[state.page]||'';
 main.innerHTML=`<section class="page">${pageHeading('',title,'')}<div class="empty">此功能尚未开放。你可以先在来信中查看事项及原文。</div></section>`;
}

const main=document.querySelector('#main');
const state={page:'home',selected:'lecture',query:'',filter:'全部',statusFilter:'全部状态',statuses:{},sourceOpen:false,quote:'',mobileDetail:false,accepted:new Map(),chat:[],candidates:[],planItem:null};
let destroyGallery=null,toastTimer=0,letterTimers=[],lastLetter=null,planOpener=null,letterId='lecture';
const searchIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg>';
const badge=()=>apiMode?`<div class="demo-badge" title="${e(apiError||('最近成功同步：'+(snapshot?.last_success_at||'从未同步')))}">${snapshot?.mode==='fixture'?'API · 合成演示数据':'API 数据'} <span>${snapshot?.demo_reference_at?e(snapshot.demo_reference_at.slice(0,10).replaceAll('-','.')):'Asia/Shanghai'}</span><button data-api-sync ${snapshot?.status==='running'?'disabled':''}>${snapshot?.status==='running'?'同步中…':'检查更新'}</button></div>`:'<div class="demo-badge" title="合成演示数据 · 固定参照时间 2026-12-07 08:00 Asia/Shanghai">演示空间 <span>2026.12.07</span></div>';
const pageHeading=(label,title,english)=>`<div class="page-heading"><h1>${title}</h1>${badge()}</div>`;
const glyphs={inbox:'<path d="M4 5h16v14H4Z"/><path d="m4 7 8 6 8-6"/>',star:'<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9Z"/>',check:'<path d="m5 12 4 4 10-10"/>',circle:'<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>',calendar:'<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M8 3v4m8-4v4M4 10h16"/>',document:'<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v5h4M9 12h6m-6 4h6"/>',arrow:'<path d="M6 12h12m-5-5 5 5-5 5"/>',book:'<path d="M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1Z"/><path d="M12 6v14"/>',spark:'<path d="m12 3 2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4Z"/>',link:'<path d="m10 7 2-2a5 5 0 0 1 7 7l-2 2M14 17l-2 2a5 5 0 0 1-7-7l2-2m1 6 8-8"/>'};
const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true">${glyphs[name]||glyphs.document}</svg>`;
function sidebarHTML(){const count=status=>items.filter(item=>state.statuses[item.id]===status).length;return `<aside class="workspace-sidebar" aria-label="来信视图"><div class="account-row"><span class="avatar">Y</span><span>${apiMode?e(document.documentElement.dataset.baymuseOwner||'我的校园'):'我的校园'}<span class="account-caption">个人空间</span></span><span class="account-chevron">⌄</span></div><div class="rail-label">资料库</div><button class="rail-link ${state.statusFilter==='全部状态'?'active':''}" data-rail-status="全部状态">${icon('inbox')}<span>全部来信</span><small>${items.length}</small></button><button class="rail-link ${state.statusFilter==='已关注'?'active':''}" data-rail-status="已关注">${icon('star')}<span>已关注</span><small>${count('已关注')}</small></button><button class="rail-link ${state.statusFilter==='已完成'?'active':''}" data-rail-status="已完成">${icon('check')}<span>已完成</span><small>${count('已完成')}</small></button><div class="rail-label category-label">分类</div>${[['活动','calendar',items.filter(i=>i.kind==='活动').length],['任务','document',items.filter(i=>i.kind==='任务').length],['通知','book',items.filter(i=>i.kind==='通知').length]].map(([kind,symbol,total])=>`<button class="rail-link ${state.filter===kind?'kind-active':''}" data-rail-kind="${kind}">${icon(symbol)}<span>${kind}</span><small>${total}</small></button>`).join('')}<div class="rail-bottom"><span class="connection-dot"></span><div>${apiMode?'API 资料库':'合成资料库'}<span>${apiMode?'来源与同步状态按后端返回展示':'3 个演示来源 · 未连接真实邮箱'}</span></div></div></aside>`;}
function toast(message){const box=document.querySelector('.toast');box.textContent=message;box.classList.add('visible');clearTimeout(toastTimer);toastTimer=setTimeout(()=>box.classList.remove('visible'),3000);}
function setTheme(theme){document.documentElement.dataset.theme=theme;document.querySelectorAll('[data-theme-choice]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.themeChoice===theme)));try{localStorage.setItem('baymuse-product-theme-v2',theme);}catch{}}
let initialTheme='dark';try{initialTheme=localStorage.getItem('baymuse-product-theme-v2')||'dark';}catch{}setTheme(initialTheme==='light'?'light':'dark');
document.querySelectorAll('[data-theme-choice]').forEach(button=>button.addEventListener('click',()=>setTheme(button.dataset.themeChoice)));
function navigate(hash){if(location.hash===hash)route();else location.hash=hash;}
function route(){
 destroyGallery?.();destroyGallery=null;state.sourceOpen=false;
 const [page,id]=location.hash.slice(1).split('/');state.page=['home','today','inbox','calendar','muse','settings'].includes(page)?page:'home';
 state.settingsSection=state.page==='settings'&&['sources','appearance','notifications','push','account','groups','imports','auto-sync'].includes(id)?id:'preferences';
 if(state.page==='inbox'&&id){state.selected=apiMode?decodeURIComponent(id):findItem(id).id;state.mobileDetail=true;}else state.mobileDetail=false;
 document.body.dataset.page=state.page;
 document.querySelectorAll('[data-page]').forEach(link=>{if(link.dataset.page===state.page)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');});
 render();window.scrollTo(0,0);if(apiMode&&state.page==='inbox'&&!apiLoading&&!apiError){const candidate=id?decodeURIComponent(id):filteredItems()[0]?.id;if(candidate)void loadDetail(candidate);}
}
function render(){
 if(apiMode&&state.page==='settings'&&state.settingsSection==='imports'){
  connectionSettings.leave();muse.leave();today.leave();messageCenter.leave();pushSettings.leave();accountSettings.leave();autoSources.leave();localSources.render();return;
 }
 localSources.leave();
 if(apiMode&&state.page==='settings'&&state.settingsSection==='auto-sync'){
  connectionSettings.leave();muse.leave();today.leave();messageCenter.leave();pushSettings.leave();accountSettings.leave();autoSources.render();return;
 }
 autoSources.leave();
 if(apiMode&&state.page==='settings'&&['account','groups'].includes(state.settingsSection)){
  connectionSettings.leave();muse.leave();today.leave();messageCenter.leave();pushSettings.leave();accountSettings.render(state.settingsSection);return;
 }
 accountSettings.leave();
 if(apiMode&&state.page==='settings'&&state.settingsSection==='push'){
  connectionSettings.leave();muse.leave();today.leave();messageCenter.leave();pushSettings.render();return;
 }
 pushSettings.leave();
 if(apiMode&&state.page==='settings'&&state.settingsSection==='notifications'){connectionSettings.leave();muse.leave();today.leave();messageCenter.render();return;}
 messageCenter.leave();
 if(apiMode&&state.page==='today'){connectionSettings.leave();muse.leave();today.render();return;}
 today.leave();
 if(apiMode&&state.page==='muse'){connectionSettings.leave();muse.render();return;}
 muse.leave();
 if(apiMode&&state.page==='settings'&&state.settingsSection!=='preferences'){connectionSettings.render(state.settingsSection);return;}
 connectionSettings.leave();
 if(apiMode&&['calendar','settings'].includes(state.page)){personalTime.renderPage(state.page);return;}
 if(apiMode&&!['home','inbox'].includes(state.page)){apiUnavailable();return;}
 ({home:renderHome,today:renderToday,inbox:renderInbox,calendar:renderCalendar,muse:renderMuse,settings:renderSettings}[state.page])();
}
function renderHome(){
 destroyGallery?.();destroyGallery=null;
 main.innerHTML='<section class="home-scene" aria-label="合成演示来信，悬停轻抖，点击查看内容"><div class="letter-space"><svg class="thread" viewBox="0 0 1440 1000" preserveAspectRatio="none" aria-hidden="true"><path/></svg><div class="gallery"></div></div><h1 class="home-title"><span class="title-main">BAYMUSE</span><span class="title-second"><em>for</em><span>GBUer</span></span></h1><a class="home-entry" href="#inbox">查看校园来信<span>↓</span></a></section>';
 destroyGallery=initGallery(openLetter);
}
function renderToday(){
 main.innerHTML=`<section class="page today-page">${pageHeading('','今日','')}<div class="today-welcome"><div><p>12 月 7 日，星期一</p><h2>早上好。</h2><span>这一周，有几件事值得留意。</span></div><a class="secondary" href="#calendar">${icon('calendar')} 查看周历</a></div><div class="today-overview"><section class="upcoming"><div class="section-top"><h2>接下来</h2><span>本周</span></div><div class="timeline-row"><time><strong>08</strong>周二</time><a href="#inbox/lecture"><div><h3>AI 交流讲座报名截止</h3><p>18:00 · 需核查报名要求</p></div><span class="small-status amber">即将截止</span></a></div><div class="timeline-row"><time><strong>09</strong>周三</time><a href="#calendar"><div><h3>示例课程</h3><p>18:30 — 20:30 · 示例教学楼 201</p></div><span class="small-status">有时间冲突</span></a></div><div class="timeline-row"><time><strong>11</strong>周五</time><a href="#inbox/project"><div><h3>提交项目简介</h3><p>17:00 · 课程与入口待核对</p></div><span>↗</span></a></div></section><aside class="week-peek"><div class="section-top"><h2>这一周</h2><span>12 月</span></div><div class="mini-week">${['一','二','三','四','五','六','日'].map((day,index)=>`<div class="${index===0?'current':''}"><span>${day}</span><strong>${index+7}</strong><i class="${[1,2,4,5].includes(index)?'has-event':''}"></i></div>`).join('')}</div><div class="week-focus">${icon('circle')}<div><strong>有一处时间重叠</strong><p>周三的讲座与示例课程重叠。</p><a href="#inbox/lecture">查看详情 →</a></div></div></aside></div><section class="today-discover"><div class="section-top"><h2>发现校园</h2><a href="#inbox">查看全部 ${icon('arrow')}</a></div><div class="discovery-grid">${[[items[0],'discovery-lecture.jpg','讲座'],[items[2],'discovery-paper.jpg','工作坊'],[items[3],'discovery-library.jpg','校园空间']].map(([item,image,kind])=>`<a class="discovery-card" href="#inbox/${item.id}"><div class="discovery-image"><img src="assets/${image}" alt="${kind}氛围配图，非真实校园场地"><span>${kind}</span></div><h3>${e(item.title)}</h3><p>${e(item.date)}${item.time?' · '+e(item.time):''}</p></a>`).join('')}</div><p class="quiet-note">合成活动与氛围配图，仅用于界面演示。</p></section></section>`;
}
function filteredItems(){return inboxTools.filter(items).filter(item=>(state.filter==='全部'||item.kind===state.filter)&&(state.statusFilter==='全部状态'||(state.statuses[item.id]||(apiMode?'未知状态':'待处理'))===state.statusFilter)&&[item.title,item.summary,item.venue||'',(sources[item.source]?.label||'')].join(' ').toLowerCase().includes(state.query.toLowerCase().trim()));}
function renderInbox(){
 const matches=apiLoading||apiError?[]:filteredItems();if(!apiMode&&matches.length&&!matches.some(item=>item.id===state.selected))state.selected=matches[0].id;
 const selected=apiMode?detailItem:(matches.length?findItem(state.selected):null);
 main.innerHTML=`<section class="page inbox-page"><div class="inbox-workspace">${sidebarHTML()}<div class="workspace-main">${pageHeading('','来信','')}<div class="reader ${state.mobileDetail?'mobile-detail':''} ${state.sourceOpen&&selected?'source-open':''}"><aside class="inbox-list" aria-label="来信列表"><label class="searchbox">${searchIcon}<input id="inbox-search" type="search" aria-label="搜索来信" placeholder="搜索来信…" value="${e(state.query)}"></label><div class="filters" role="group" aria-label="事项类别">${['全部','活动','任务','通知'].map(filter=>`<button type="button" data-filter="${filter}" aria-pressed="${filter===state.filter}">${filter}</button>`).join('')}</div><div class="list-summary"><span>${matches.length} 项事项</span><label><span class="sr-only">个人状态筛选</span><select id="status-filter" aria-label="个人状态筛选">${['全部状态','待处理','已关注','已忽略','已完成'].map(s=>`<option ${state.statusFilter===s?'selected':''}>${s}</option>`).join('')}</select></label></div>${inboxTools.controls(matches)}<div class="list-rows">${matches.length?matches.map(item=>`<div class="inbox-selectable-row">${inboxTools.checkbox(item)}<button class="mail-row" type="button" data-item="${e(item.id)}" aria-pressed="${item.id===state.selected}"><span class="mail-row-top"><span class="sender-mark ${item.kind==='任务'?'task':item.kind==='通知'?'notice':''}">${icon(item.kind==='任务'?'document':item.kind==='通知'?'book':'calendar')}</span><span class="sender-name">${e((sources[item.source]?.label||'来源待载入').replace('合成',''))}</span><time>${e(item.date.split(' · ')[0])}</time></span><h2>${e(item.title)}</h2><p class="mail-excerpt">${e(item.summary)}</p><span class="mail-row-bottom"><span class="type-label">${e(item.category)}</span><span>${apiMode&&item.reviewStatus==='needs_review'?'待核对':item.conflict?'有时间冲突':item.time?'时间已提取':'需核对'}</span></span></button></div>`).join(''):apiLoading?'<div class="empty" role="status">正在读取来信…</div>':apiError?`<div class="empty" role="alert"><p>${e(apiError)}</p><button class="text-link" data-api-retry>重新读取 ↗</button></div>`:'<div class="empty"><p>没有找到这类来信。</p><button class="text-link" data-reset>清除筛选 ↗</button></div>'}</div><div class="list-end">${apiMode?`${currentReadEndpoint()==='events'?'旧活动兼容视图':capabilities?.features.items!=='ready'?'当前来源仅提供活动，其他类别尚未接入':'已接入事项读取'}`:"已显示全部合成来信"}</div></aside><article class="detail" aria-label="事项详情">${apiMode&&apiError?`<div class="empty" role="alert"><button class="mobile-back" data-list-back>← 返回列表</button><p>${e(apiError)}</p><button class="text-link" data-api-retry>重新读取 ↗</button></div>`:apiMode&&(detailLoading||apiLoading)?'<div class="empty" role="status"><button class="mobile-back" data-list-back>← 返回列表</button>正在读取详情…</div>':apiMode&&detailError?`<div class="empty" role="alert"><button class="mobile-back" data-list-back>← 返回列表</button><p>${e(detailError)}</p><button class="text-link" data-detail-retry>重试详情 ↗</button>${changeDecisionState.uncertain&&changeDecisionState.snapshot?'<p>原事项可能已合并；如需核查决策结果，可安全重放同一决策。</p><button class="text-link" data-change-replay>用相同决策核查结果</button>':''}</div>`:selected?detailHTML(selected):'<div class="empty">试试其他关键词或分类。</div>'}</article>${state.sourceOpen&&selected?sourceHTML(selected):''}</div></div></div></section>`;
 inboxTools.bind(main,matches);
 const search=document.querySelector('#inbox-search');search.addEventListener('input',()=>{state.query=search.value;state.sourceOpen=false;if(apiMode){clearTimeout(searchTimer);searchTimer=setTimeout(loadApi,250);return;}const start=search.selectionStart;renderInbox();const next=document.querySelector('#inbox-search');next.focus({preventScroll:true});if(next.type==='text')next.setSelectionRange(start,start);});
 document.querySelector('#status-filter').onchange=event=>{state.statusFilter=event.target.value;state.sourceOpen=false;renderInbox();refreshApiSelection();};
 document.querySelector('#user-status')?.addEventListener('change',event=>{if(apiMode){const id=detailItem?.id;if(id)void userStatuses.save(id,event.target.value);return;}state.statuses[state.selected]=event.target.value;const sidebar=document.querySelector('.workspace-sidebar');if(sidebar)sidebar.outerHTML=sidebarHTML();toast('已在本次演示中更新个人状态');});
}
function detailHTML(item){
 if(apiMode)return apiDetailHTML(item);
 let externalUrl=null;
 if(apiMode&&item.actionUrl){try{const url=new URL(item.actionUrl);if(['http:','https:'].includes(url.protocol))externalUrl=url.href;}catch{}}
 return `<div class="detail-toolbar"><button class="mobile-back" data-list-back>← 返回列表</button><span class="toolbar-folder">${icon('inbox')}<span>全部来信</span><span class="toolbar-slash">/</span>${e(item.category)}</span><label><span class="sr-only">个人状态</span><select class="status-control" id="user-status" aria-label="个人状态">${['待处理','已关注','已忽略','已完成'].map(s=>`<option ${(state.statuses[item.id]||'待处理')===s?'selected':''}>${s}</option>`).join('')}</select></label></div><div class="detail-content"><div class="document-sender"><span class="sender-avatar">${sources[item.source].type==='邮箱'?'通':'校'}</span><div><strong>${e((sources[item.source]?.label||'来源待载入').replace('合成',''))}</strong><span>${e(sources[item.source].sent)} <i>·</i> ${apiMode?(snapshot?.mode==='fixture'?'API 合成资料':'API 来源'):'合成资料'}</span></div></div><h2>${e(item.title)}</h2><p class="detail-intro">${e(item.summary)}</p><section class="extracted-section"><div class="section-top"><h3>事项信息</h3><span>${icon('spark')} 已整理</span></div><div class="detail-facts"><dl class="fact"><dt>${icon('calendar')}${item.kind==='任务'?'提交截止':'活动时间'}</dt><dd>${e(item.kind==='任务'?item.due:item.date)}${item.time?`<span>${e(item.time)}</span>`:item.kind!=='任务'?'<span>未提供完整时段</span>':''}</dd></dl><dl class="fact"><dt>${icon('document')}地点</dt><dd>${e(item.venue||'原文未提供')}</dd></dl><dl class="fact"><dt>${icon('circle')}${item.kind==='任务'?'提交入口':'报名截止'}</dt><dd>${e(item.kind==='任务'?'原文未提供':item.due||'原文未提供')}</dd></dl><dl class="fact"><dt>${icon('check')}参加条件</dt><dd>${e(item.eligibility||'尚未明确')}</dd></dl></div></section><div class="review-note">${icon('circle')}<div><span class="review-title">${item.conflict?'时间冲突，需要核对':item.review.length?'还有信息需要确认':'尚未完成个人匹配核查'}</span>${item.review.map(reason=>`<p>${e(reason)}</p>`).join('')}</div></div><section class="evidence-section"><div class="evidence-heading"><h3>来源依据</h3><span>查看原文 ${icon('arrow')}</span></div>${item.evidence.map((evidence,index)=>`<button class="evidence" data-evidence="${index}" type="button"><span class="field-label">${e(evidence.field)}</span><q>${e(evidence.quote)}</q><span class="arrow">↗</span></button>`).join('')}</section><div class="detail-actions">${apiMode?(externalUrl?`<a class="secondary" href="${e(externalUrl)}" target="_blank" rel="noopener noreferrer">打开原入口 ↗</a>`:'<button class="secondary" disabled>没有可用入口</button>'):""}<button class="primary" data-plan="${item.id}" ${apiMode||!item.start?'disabled':''}>预览安排 ${icon('arrow')}</button><button class="secondary" data-source>${icon('link')} 完整原文</button></div><p class="detail-footnote">${apiMode?'当前仅查看来源；安排保存、报名与提醒未接入。':item.kind==='任务'?'仅有截止时间，暂不分配工作时段。':!item.start?'时间未知，暂不能安排确定时段。':'演示安排不会创建真实报名或提醒。'}</p></div>`;
}
function sourceHTML(item){if(apiMode)return apiSourceHTML();const source=sources[item.source];const highlighted=state.quote&&source.body.includes(state.quote)?source.body.split(state.quote).map(e).join(`<mark>${e(state.quote)}</mark>`):e(source.body);return `<aside class="source-panel" aria-label="来源原文"><div class="source-panel-top"><span>${icon('document')} 来源原文</span><button class="close-source" data-source-close aria-label="关闭原文">×</button></div><div class="source-content"><div class="source-kind">${e(source.type)} <span>· ${apiMode?(snapshot?.mode==='fixture'?'API 合成资料':'API 来源'):'合成资料'}</span></div><h3>${e(source.subject.replace('[合成] ',''))}</h3><p class="source-date">${e(source.label)}<br>${e(source.sent)}</p><div class="source-body">${highlighted}</div><p class="source-info">${apiMode?'来源正文 · 引文按原文高亮':'完整合成正文 · 引文按原文高亮<br>example.invalid 为演示入口。'}</p></div></aside>`;}
function openDemoSource(quote=''){state.quote=quote;state.sourceOpen=true;renderInbox();requestAnimationFrame(()=>{const close=document.querySelector('[data-source-close]');close?.focus({preventScroll:true});document.querySelector('.source-body mark')?.scrollIntoView({block:'nearest',behavior:'smooth'});});}
function renderCalendar(){
 const events=[{...course,kind:'course'},...Array.from(state.accepted.values()).map(item=>({id:item.id,title:item.title,day:Number(item.start.slice(8,10))-7,startHour:Number(item.start.slice(11,13))+Number(item.start.slice(14,16))/60,endHour:Number(item.end.slice(11,13))+Number(item.end.slice(14,16))/60,time:item.time,kind:'accepted'}))];
 main.innerHTML=`<section class="page calendar-page">${pageHeading('','日程','')}<div class="calendar-toolbar"><div class="calendar-month">2026 年 12 月 <span>7 — 13 日</span></div><span class="week-view">周视图 <span>⌄</span></span></div><div class="calendar-layout"><aside class="unscheduled"><div class="task-list-heading"><h2>待安排</h2><span>${3-state.accepted.size}</span></div><p class="task-list-description">从来信中整理的活动与任务</p>${[items[1],...items.filter(i=>i.start&&!state.accepted.has(i.id))].map(item=>`<button class="task-mini" data-${item.start?'plan':'goto'}="${item.id}"><span class="task-checkbox"></span><div><h3>${e(item.title)}</h3><span>${e(item.due?'截止 '+item.due:item.date)}</span><span class="task-category">${e(item.category)}</span></div></button>`).join('')}<div class="calendar-note">${icon('circle')}<p>先预览，再确认。<br>截止任务不会自动占用时段。<br>演示安排刷新后重置。</p></div></aside><div class="week-scroll"><div class="week"><div class="week-head"><div class="calendar-timezone">GMT+8</div>${['一','二','三','四','五','六','日'].map((d,i)=>`<div class="day-head ${i===0?'today':''}">周${d}<strong>${i+7}</strong></div>`).join('')}</div><div class="all-day-row"><span>截止</span>${Array.from({length:7},(_,i)=>`<div>${i===1?'<button class="deadline-chip" data-goto="lecture">18:00 报名截止</button>':i===4?'<button class="deadline-chip task" data-goto="project">17:00 提交简介</button>':''}</div>`).join('')}</div><div class="week-body"><div class="hour-lines">${Array.from({length:13},(_,i)=>`<div class="hour-line"><span>${String(i+8).padStart(2,'0')}:00</span></div>`).join('')}</div><div class="day-columns">${Array.from({length:7},(_,i)=>`<div class="day-column">${events.filter(event=>event.day===i).map(event=>`<button class="calendar-event ${event.kind}" style="top:${(event.startHour-8)*44}px;height:${Math.max(42,(event.endHour-event.startHour)*44)}px" data-${event.kind==='course'?'course':'goto'}="${event.id}"><strong>${e(event.title)}</strong><small>${e(event.time)}</small></button>`).join('')}</div>`).join('')}</div></div></div></div></div><div class="calendar-legend"><span class="course-dot">课程</span><span class="accepted-dot">演示安排 ${state.accepted.size}</span><span>固定演示周</span></div></section>`;
}
function renderMuse(){
 main.innerHTML=`<section class="page muse-page">${pageHeading('','Muse','')}<div class="muse-layout"><section class="conversation" aria-label="助理对话"><div class="conversation-content">${state.chat.length?state.chat.map(message=>`<div class="chat-message ${message.role}"><span class="message-avatar">${message.role==='user'?'Y':icon('spark')}</span><div><span class="message-author">${message.role==='user'?'你':'Muse'}${message.role==='user'?'':'<small>演示</small>'}</span><p>${e(message.text)}</p>${message.source?`<button class="chat-citation" data-goto="${message.source}">${icon('link')} 来源 · ${e(findItem(message.source).title)}</button>`:''}</div></div>`).join(''):`<div class="muse-intro"><span class="muse-symbol">${icon('spark')}</span><h2 class="muse-greeting">想了解校园里的什么？</h2><p class="muse-description">从你的来信和课表出发，一起理清下一步。</p><div class="prompt-list"><button data-prompt="这周有什么值得关注？">${icon('calendar')}<span>看看本周的活动</span>${icon('arrow')}</button><button data-prompt="AI讲座和课程冲突吗？">${icon('circle')}<span>检查讲座与课程冲突</span>${icon('arrow')}</button><button data-prompt="这周有哪些材料要提交？">${icon('document')}<span>整理待提交的材料</span>${icon('arrow')}</button></div></div>`}</div><div class="composer"><form class="chat-form"><label class="sr-only" for="chat-input">向助理提问</label><input id="chat-input" placeholder="向 Muse 提问…" autocomplete="off" required maxlength="500"><button type="submit" aria-label="发送问题">↑</button></form><p class="assistant-mode">固定规则演示，未连接模型。安排由你确认。</p></div></section><aside class="candidates" aria-label="建议与依据"><h2 class="section-label">${icon('document')} 相关事项</h2>${state.candidates.length?state.candidates.map(id=>{const item=findItem(id);return `<article class="candidate"><span class="tag">${e(item.category)} · ${e(item.date)}</span><h3>${e(item.title)}</h3><p>${e(item.time||'截止 '+item.due)}<br>${e(item.venue||'具体要求需核对原文')}</p><div class="candidate-warning">${icon('circle')}<p>${e(item.review.join('；'))}</p></div><button class="text-link" data-goto="${item.id}">查看来源与详情 ↗</button>${item.start?`<button class="primary" data-plan="${item.id}">预览安排 ${icon('arrow')}</button>`:''}</article>`;}).join(''):`<div class="candidate-placeholder">${icon('link')}<p>相关的来信会显示在这里</p><span>包含时间、来源与待确认信息</span></div>`}</aside></div></section>`;
 document.querySelector('.chat-form').onsubmit=event=>{event.preventDefault();const input=document.querySelector('#chat-input');if(input.value.trim())askMuse(input.value.trim());};
}
function askMuse(question){
 let answer,ids;
 if(/^(你好|您好|嗨|哈喽|早上好|下午好|晚上好|hello|hi|hey)[\s，。！？,.!?~～]*$/i.test(question)){ids=[];answer=GREETING_ANSWER;}
 else if(/提交|材料|任务/.test(question)){ids=['project'];answer='样例里有一项项目简介需要在12月11日17:00前提交。尚未确认你是否修读示例课程，原文也没有提交入口，请先核对。';}
 else if(/明天/.test(question)){ids=[];answer='按固定演示参照日12月7日计算，明天是12月8日，现有样例没有当天举行的活动。AI交流讲座的报名在当天18:00截止，报名截止与活动时间不同。';}
 else if(/冲突|讲座|AI/i.test(question)){ids=['lecture'];answer='AI交流讲座的12月9日19:00—20:00，与示例课程18:30—20:30重叠。暂不建议直接加入；你可以先查看来源和安排预览。';}
 else if(/这周|本周|工作坊|活动|关注/.test(question)){ids=['workshop'];answer='合成样例里有12月12日14:00—16:00的校园纸艺工作坊。参加条件与名额尚未公布；当前课表也只覆盖一条示例课程，不能据此保证全时段无冲突。';}
 else{ids=[];answer='这个小样只演示校园活动、材料提交与示例课程冲突三类问题，尚未连接真实模型。可以试试上面的示例问题。';}
 state.chat.push({role:'user',text:question},{role:'assistant',text:answer,source:ids[0]});state.candidates=ids;renderMuse();document.querySelector('#chat-input').focus({preventScroll:true});
}
function renderSettings(){main.innerHTML=`<section class="page">${pageHeading('YOUR SPACE, YOUR PREFERENCES','设置','Settings')}<div class="settings-grid"><aside class="settings-menu">外观与体验<br>来源与隐私<br>个人偏好</aside><div class="settings-section"><h2>个人设置</h2><div class="setting-row"><div>外观<p>深浅主题可在右下角切换，选择保存在本机。</p></div><span class="tag">可用</span></div><div class="setting-row"><div>信息来源<p>当前只有合成演示数据，没有连接邮箱或群聊。</p></div><span class="disabled-label">未连接</span></div><div class="setting-row"><div>兴趣与课表<p>小样使用固定兴趣和一条示例课程。</p></div><button disabled class="secondary">尚未接入</button></div><div class="setting-row"><div>通知与安静时段<p>邮件、浏览器推送与后台提醒尚未接入。</p></div><button disabled class="secondary">尚未接入</button></div><div class="setting-row"><div>数据与隐私<p>不采集真实个人信息。状态和演示日程仅保留到页面刷新。</p></div><span class="disabled-label">本地演示</span></div></div></div></section>`;}
function showPlan(id){
 if(apiMode){void personalTime.preview(id);return;}
 const item=findItem(id);if(!item.start)return;state.planItem=id;planOpener=document.activeElement;
 document.querySelector('#plan-content').innerHTML=`<div class="plan-item-title">${e(item.title)}</div><div class="plan-facts">${e(item.date)}<br>${e(item.time)}<br>${e(item.venue)}</div><p class="plan-warning">${item.conflict?'与示例课程 18:30—20:30 有明确时间冲突，请先核对。':'课表仅含一条示例记录，无法确认完整时间覆盖。参加条件仍需核对。'}</p>${state.accepted.has(id)?'<p class="quiet-note">此事项已在本次演示中加入，无需重复保存。</p><button class="primary" data-plan-calendar>查看演示日程 ↗</button>':`<label class="plan-check"><input id="acknowledge-plan" type="checkbox">我已查看上述提示，并确认只加入本次演示日程。</label><button class="primary" id="confirm-plan" disabled>确认加入演示日程 <span>↗</span></button>`}<p class="quiet-note">没有真实保存、报名、预约或发送提醒。刷新后重置。</p>`;
 const check=document.querySelector('#acknowledge-plan'),confirm=document.querySelector('#confirm-plan');if(check)check.onchange=()=>confirm.disabled=!check.checked;
 if(confirm)confirm.onclick=()=>{if(!check.checked||state.accepted.has(id))return;state.accepted.set(id,item);document.querySelector('#plan-dialog').close();toast('已加入本次演示日程，未创建真实安排');if(state.page==='calendar')renderCalendar();};
 document.querySelector('[data-plan-calendar]')?.addEventListener('click',()=>{document.querySelector('#plan-dialog').close();navigate('#calendar');});
 document.querySelector('#plan-dialog').showModal();
}
function openLetter(button,index){
 if(!items.length){toast(apiError||'当前没有可打开的事项，请查看来信页状态');return;}
 const dialog=document.querySelector('#letter-dialog');if(dialog.open)return;
 lastLetter=button;letterId=items[index%items.length].id;
 const item=findItem(letterId),flight=dialog.querySelector('.flight');
 dialog.querySelector('#letter-title').textContent=item.title;
 dialog.querySelector('.letter-keywords').textContent=[item.date,item.time,item.venue].filter(Boolean).join(' · ');
 dialog.querySelector('.letter-line').textContent=item.review[0]||item.summary||'';
 dialog.querySelector('.letter-envelope').src=button.querySelector('img').src;
 flight.className='flight';button.classList.add('is-opening');dialog.showModal();
 const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
 letterTimers.push(setTimeout(()=>{if(dialog.open)flight.classList.add('revealed');},reduced?0:30));
 letterTimers.push(setTimeout(()=>{if(dialog.open)dialog.querySelector('.letter-detail').focus({preventScroll:true});},reduced?0:400));
}
const letterDialog=document.querySelector('#letter-dialog'),planDialog=document.querySelector('#plan-dialog');
const scheduleReview=createScheduleReview({api,dialog:planDialog,e,navigate,onChanged:()=>personalTime.refresh()});
const personalTime=createPersonalTime({api,main,dialog:planDialog,inspectSaved:id=>scheduleReview.open(id),getCapabilities:()=>capabilities,getReference:()=>snapshot?.demo_reference_at||new Date().toISOString(),getPage:()=>state.page==='settings'&&state.settingsSection!=='preferences'?state.settingsSection:state.page,heading:title=>pageHeading('',title,''),notify:toast,navigate,e,icon,isFixture:()=>snapshot?.mode==='fixture',isChecking:()=>apiLoading,getApiError:()=>apiError});
const reminderControls=apiMode?createReminderControls({api,e,onChanged:()=>messageCenter.refresh(),openItem:id=>openTodayInbox(id),configurePush:()=>navigate('#settings/push')}):null;
const messageCenter=createMessageCenter({api,main,e,heading:title=>pageHeading('',title,''),openItem:id=>openTodayInbox(id),openReminders:id=>reminderControls?.open(id)});
const accountSettings=createAccountSettings({main,e,heading:title=>pageHeading('',title,'')});
const localSources=createLocalSources({main,e,heading:title=>pageHeading('',title,'')});
const autoSources=createAutoSources({main,e,heading:title=>pageHeading('',title,'')});
const connectionSettings=createConnectionSettings({api,main,e,heading:title=>pageHeading('',title,''),getSection:()=>state.settingsSection});
const pushSettings=createPushSettings({api,main,e,heading:title=>pageHeading('',title,'')});
const muse=createMuse({api,main,e,icon,heading:title=>pageHeading('',title,''),canPreview:item=>personalTime.canPreview(item),preview:id=>personalTime.preview(id),navigate});
const userStatuses=new UserStatusStore({read:(id,signal)=>api.detail(id,signal),write:(id,status,signal)=>api.saveUserStatus(id,status,signal),canWrite:canSaveUserStatus,changed:onUserStatusChanged});
const inboxTools=createInboxTools({e,statuses:userStatuses,canWrite:canSaveUserStatus,repaint:paintInbox,scopeChanged:()=>refreshApiSelection(),reference:()=>snapshot?.mode==='fixture'?snapshot.demo_reference_at||'2026-12-07T08:00:00+08:00':new Date().toISOString()});
function openTodayInbox(id){state.query='';state.filter='全部';state.statusFilter='全部状态';navigate(id?'#inbox/'+encodeURIComponent(id):'#inbox');void loadApi();}
const today=createToday({api,main,e,icon,openItem:id=>openTodayInbox(id),openInbox:()=>openTodayInbox(),statusEpoch:()=>userStatuses.epoch(),reconcileItems:(items,epoch)=>items.map(item=>userStatuses.ingest(item,epoch)),applyCurrentStatus:items=>items.map(item=>({...item,userStatus:userStatuses.view(item.id).status??undefined}))});
document.querySelector('.skip')?.addEventListener('click',event=>{event.preventDefault();main.focus();},{signal:lifecycle.signal});

document.querySelector('[data-close=letter]').onclick=()=>letterDialog.close();document.querySelector('[data-close=plan]').onclick=()=>{if(!apiMode||(!personalTime.isSaving()&&!scheduleReview.isSaving()))planDialog.close();};
document.querySelector('.letter-detail').onclick=()=>{letterDialog.close();state.query='';state.filter='全部';state.statusFilter='全部状态';navigate(`#inbox/${letterId}`);};
letterDialog.addEventListener('click',event=>{if(event.target===letterDialog)letterDialog.close();});
letterDialog.addEventListener('close',()=>{letterTimers.forEach(clearTimeout);letterTimers=[];lastLetter?.classList.remove('is-opening');lastLetter?.focus({preventScroll:true});});
planDialog.addEventListener('close',()=>planOpener?.isConnected&&planOpener.focus({preventScroll:true}));
planDialog.addEventListener('click',event=>{if(event.target!==planDialog)return;if(apiMode&&(personalTime.isSaving()||scheduleReview.isSaving()))return;const r=planDialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)planDialog.close();});
main.addEventListener('click',async event=>{
 const target=event.target.closest('button');if(!target)return;
 if(target.dataset.changeAction){beginChangeDecision(target.dataset.changeAction);}
 else if(target.hasAttribute('data-change-submit')){void runChangeDecision();}
 else if(target.hasAttribute('data-change-back')){changeDecisionState={...changeDecisionState,action:null,ack:false,error:'',busy:false};paintInbox();}
 else if(target.hasAttribute('data-change-refresh')){const id=detailItem?.id;if(id)void loadDetail(id);}
 else if(target.hasAttribute('data-change-replay')){void runChangeDecision(true);}
 else if(target.hasAttribute('data-status-action')){const id=target.dataset.statusId;if(detailItem?.id===id){if(target.dataset.statusAction==='retry')void userStatuses.retry(id);else if(target.dataset.statusAction==='verify')void userStatuses.verify(id);}}
 else if(target.hasAttribute('data-api-retry')){void loadApi();}
 else if(target.hasAttribute('data-api-sync')){void syncApi();}
 else if(target.dataset.railStatus){state.statusFilter=target.dataset.railStatus;state.filter='全部';state.sourceOpen=false;renderInbox();refreshApiSelection();}
 else if(target.dataset.railKind){state.filter=target.dataset.railKind;state.sourceOpen=false;renderInbox();refreshApiSelection();}
 else if(target.dataset.filter){state.filter=target.dataset.filter;state.sourceOpen=false;renderInbox();refreshApiSelection();}
 else if(target.hasAttribute('data-detail-retry')){void loadDetail(state.selected);}
 else if(target.hasAttribute('data-source-retry')){void openApiSource(sourceSelection,true);}
 else if(target.hasAttribute('data-source-id')){void openApiSource({kind:'source',sourceId:target.dataset.sourceId});}
 else if(target.dataset.item){state.sourceOpen=false;navigate(`#inbox/${encodeURIComponent(target.dataset.item)}`);}
 else if(target.hasAttribute('data-reset')){inboxTools.reset();state.query='';state.filter='全部';state.statusFilter='全部状态';if(apiMode)void loadApi();else renderInbox();}
 else if(target.hasAttribute('data-list-back')){navigate('#inbox');}
 else if(target.hasAttribute('data-evidence')){const evidence=(apiMode?detailItem:findItem(state.selected)).evidence[Number(target.dataset.evidence)];if(apiMode)void openApiSource({kind:'evidence',evidence});else openDemoSource(evidence.quote);}
 else if(target.hasAttribute('data-source')){if(apiMode)void openApiSource({kind:'primary'});else openDemoSource();}
 else if(target.hasAttribute('data-source-close')){sourceVersion++;state.sourceOpen=false;renderInbox();document.querySelector('[data-source]')?.focus({preventScroll:true});}
 else if(target.hasAttribute('data-reminder-settings')){void reminderControls?.open(target.dataset.reminderSettings);}
 else if(target.dataset.plan){showPlan(target.dataset.plan);}
 else if(target.dataset.goto){state.query='';state.filter='全部';state.statusFilter='全部状态';navigate(`#inbox/${target.dataset.goto}`);}
 else if(target.dataset.prompt){askMuse(target.dataset.prompt);}
 else if(target.hasAttribute('data-course')){toast('示例课程 · 12月9日 18:30—20:30 · 示例教学楼201');}
});
main.addEventListener('change',event=>{
 if(event.target.matches('[data-change-ack]')){changeDecisionState={...changeDecisionState,ack:event.target.checked};paintInbox();document.querySelector('[data-change-submit]')?.focus({preventScroll:true});}
});
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&state.sourceOpen&&!document.querySelector('dialog[open]')){sourceVersion++;state.sourceOpen=false;renderInbox();document.querySelector('[data-source]')?.focus({preventScroll:true});}}, {signal: lifecycle.signal});
window.addEventListener('hashchange',route, {signal: lifecycle.signal});route();if(apiMode)void loadApi().then(pollSync);
return () => { inboxTools.dispose();localSources.dispose();autoSources.dispose();reminderControls?.dispose();scheduleReview.dispose();messageCenter.dispose();today.dispose();userStatuses.dispose();muse.dispose();accountSettings.dispose();connectionSettings.dispose();personalTime.dispose();pushSettings.dispose();disposed=true;requestVersion++;detailVersion++;sourceVersion++;clearTimeout(searchTimer);clearTimeout(pollTimer);lifecycle.abort(); destroyGallery?.(); clearTimeout(toastTimer); letterTimers.forEach(clearTimeout); };
}
