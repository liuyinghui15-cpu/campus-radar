import { intervalForm, confirmedOverlaps } from '../personal-time';
import { prepareScheduleChange, scheduleUpdateState, scheduleEditBlock, sameScheduleSnapshot, matchesScheduleChange } from '../schedule-review';
import { reminderStatus, reminderChannel, deliveryLabel } from '../notifications';

/** Explicit confirmation; ambiguous writes are reconciled only by GET. */
export function createScheduleReview({api,dialog,e,navigate,onChanged=()=>{}}){
 const lifetime=new AbortController(),pending=new Map();
 let state=null,generation=0,disposed=false,controller=null,opener=null;
 const content=()=>dialog.querySelector('#plan-content');
 const time=value=>new Intl.DateTimeFormat('zh-CN',{timeZone:state?.timezone||'Asia/Shanghai',year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value));
 const button=(action,text,disabled=false,kind='text-link')=>`<button type="button" class="${kind}" data-schedule-review="${action}" ${disabled?'disabled':''}>${text}</button>`;
 const block=s=>s.reminderError?'关联提醒尚未核查，暂不能提交。':s.reminders?.some(r=>!['pending','failed','submitted','cancelled'].includes(r.status))?'有处理中或未知状态的提醒，请稍后重新核查。':'';
 function capture(){
  const form=dialog.querySelector('#schedule-review-form');if(!form||!state)return;
  const data=new FormData(form);state.draft=Object.fromEntries(['title','start','end','offset','endOffset'].map(key=>[key,String(data.get(key)||'')]));
 }
 function render(){
  if(!state||disposed||!dialog.open)return;
  const s=state,entry=s.entry;
  dialog.querySelector('[data-close=plan]').disabled=Boolean(s.busy);
  if(s.loading){content().innerHTML='<p class="quiet-note" role="status">正在读取最新日程、关联事项与提醒…</p>';return;}
  if(s.error){content().innerHTML=`<p class="pt-error" role="alert">${e(s.error)}</p>${button('refresh','重新读取')}`;return;}
  if(s.success){content().innerHTML=`<p class="schedule-write-success" role="status" tabindex="-1">${e(s.success)}</p><p class="quiet-note">${e(s.afterNote||'')}没有创建新提醒。已提交的通知和邮件无法撤回，送达或已读情况须另行核查。</p>${button('done','返回日程')}`;return;}
  const editBlock=scheduleEditBlock(entry,s.item),commonBlock=block(s),locked=Boolean(s.busy||s.uncertain||s.refreshRequired);
  const updateState=scheduleUpdateState(entry,s.item);
  const pendingNotice=s.mode==='edit'?'本次保存将接受最新事项版本，并作废该日程旧版本待处理或失败的提醒；请核对来源和安排。':'发现待确认的事项更新；当前日程仍绑定原确认版本。若要接受新版本，请核对来源和安排后进入编辑并确认。';
  const updateNotice=updateState==='pending'?pendingNotice:({unknown:'暂无法核实日程对应的事项版本，请重新读取并查看来源。',inconsistent:'读取到的事项版本早于原确认版本，版本顺序异常；请重新核查。'})[updateState];
  const reminders=s.reminders?`<ul class="schedule-review-reminders">${s.reminders.map(r=>`<li>${e(reminderChannel(r.channel))} · ${e(reminderStatus(r.status))} · ${e(deliveryLabel(r))}</li>`).join('')||'<li>本次没有读取到关联提醒。</li>'}</ul>`:'';
  const header=`<h3 class="plan-item-title">${e(entry.title)}</h3><p class="plan-facts">${e(time(entry.start_at))} — ${e(time(entry.end_at))}<br>${e(s.timezone)} · ${entry.status==='confirmed'?'已确认':'暂定'}</p>${entry.item_id?`<p class="quiet-note">原确认版本 ${entry.item_revision??'未知'}；${s.item?'当前事项版本 '+s.item.revision:'关联事项待核查'}。</p>${button('item','查看关联事项与来源 ↗',s.busy)}`:''}${s.itemError?`<p class="pt-error" role="alert">${e(s.itemError)}</p>`:''}${s.reminderError?`<p class="pt-error" role="alert">提醒暂无法核查：${e(s.reminderError)}</p>`:''}${reminders}`;
  let panel='';
  if(s.mode==='edit'){
   const d=s.draft;
   panel=`<form id="schedule-review-form" class="personal-time-form"><fieldset ${locked?'disabled':''}><label class="pt-field">安排名称<input name="title" required maxlength="300" value="${e(d.title)}"></label><div class="pt-time-pair">${[['start','开始时间','datetime-local'],['offset','开始 UTC 偏移','text'],['end','结束时间','datetime-local'],['endOffset','结束 UTC 偏移','text']].map(([key,label,type])=>`<label>${label}<input name="${key}" type="${type}" ${type==='datetime-local'?'step="1"':''} required value="${e(d[key])}"></label>`).join('')}</div><button type="submit" class="secondary">预览修改</button></fieldset></form>`;
  }
  if(s.preview){
   const p=s.preview,overlaps=confirmedOverlaps(s.entries.filter(value=>value.id!==entry.id),p.start_at,p.end_at);
   const acceptsRevision=Number.isSafeInteger(p.item_revision)&&p.item_revision!==entry.item_revision;
   const reminderNote=acceptsRevision?'本次确认将接受最新事项版本，并作废该日程旧版本待处理或失败的提醒；本次不创建新提醒。':p.timeChanged?'确认改期将撤销这项安排下等待处理或处理失败的旧提醒；本次不会创建新提醒。':'起止时刻未变，旧提醒保留。';
   panel+=`<section class="schedule-change-preview" aria-label="修改前后对比"><h3>修改预览</h3><dl><dt>原名称</dt><dd>${e(entry.title)}</dd><dt>新名称</dt><dd>${e(p.title)}</dd><dt>原时间</dt><dd>${e(time(entry.start_at))} — ${e(time(entry.end_at))}</dd><dt>预览时间</dt><dd>${e(time(p.start_at))} — ${e(time(p.end_at))}</dd></dl><p class="quiet-note">${p.timeChanged?'时间发生变化。':'起止时刻相同，仅名称或时间写法可能改变。'}${overlaps.length?' 与已确认安排重叠：'+e(overlaps.map(value=>value.title).join('、')):' 个人时间覆盖未必完整，不能保证无冲突。'}</p><p class="quiet-note">${reminderNote}已提交或处理中消息无法撤回。</p>${confirmation('save','保存修改',Boolean(editBlock||commonBlock))}</section>`;
  }
  if(s.mode==='cancel')panel=`<section class="schedule-change-preview" aria-label="取消安排预览"><h3>取消预览</h3><p>确认后这项个人安排将从日历移除；原事项、来源和个人完成状态仍会保留。</p><p class="quiet-note">当前没有取消安排或提醒。确认取消将撤销关联的等待处理或处理失败提醒；已提交或处理中消息无法撤回，不会新建提醒。</p>${confirmation('remove','确认取消',Boolean(commonBlock))}</section>`;
  function confirmation(action,label,blocked){
   const acceptUpdate=action==='save'&&updateState==='pending';
   const ackText=acceptUpdate?'已核对来源和安排；本次保存将接受最新事项版本，旧版本待处理或失败的提醒将被作废。':`已核对并确认${action==='remove'?'取消':'修改'}安排及其后果。`;
   return `<label class="pt-ack"><input type="checkbox" data-schedule-ack ${s.ack?'checked':''} ${locked||blocked?'disabled':''}>${ackText}</label>${button(action,s.busy?'正在核查并提交…':label,locked||blocked||!s.ack,'primary')}`;
  }
  content().innerHTML=header+(updateNotice?`<p class="pt-error schedule-update-notice" role="status">${e(updateNotice)}</p>`:'')+`<div class="message-actions">${button('edit','预览改期',locked)}${button('cancel','预览取消',locked)}${button('refresh',s.uncertain?'核查保存结果':'重新读取',s.busy)}</div>`+panel+`${editBlock&&s.mode==='edit'?`<p class="pt-error" role="status">${e(editBlock)}</p>`:''}${commonBlock?`<p class="pt-error" role="status">${e(commonBlock)}</p>`:''}${s.formError?`<p class="pt-error" role="alert" tabindex="-1">${e(s.formError)}</p>`:''}<p class="quiet-note">预览不会写入；核对并明确确认后才会保存。来源取消候选与新提醒设置仍待后续接通。</p>`;
 }
 async function snapshot(id,signal){
  const deadline=AbortSignal.timeout(30000);signal=signal?AbortSignal.any([signal,deadline]):deadline;
  const [caps,sync]=await Promise.all([api.capabilitySnapshot(signal),api.syncStatus(signal)]);
  if(caps.data_mode!==sync.mode||!['real','fixture'].includes(sync.mode))throw new Error('日程与服务数据模式不一致，请重新核查');
  if(sync.mode==='fixture'&&!Number.isFinite(Date.parse(sync.demo_reference_at)))throw new Error('合成服务缺少有效演示参照时间');
  if(caps.features.schedule!=='ready')throw new Error('当前服务尚未开放日程读取');
  const [entries,prefs]=await Promise.all([api.schedule(signal),api.preferences(signal)]);
  const entry=entries.find(value=>value.id===id);
  const [item,reminders]=await Promise.allSettled([entry?.item_id?api.detail(entry.item_id,signal):Promise.resolve(null),caps.features.notifications==='ready'?api.reminders(id,signal):Promise.reject(new Error('当前服务尚未开放关联提醒读取'))]);
  return {entry,entries,timezone:prefs.timezone,dataMode:sync.mode,item:item.status==='fulfilled'?item.value:null,itemError:item.status==='rejected'?item.reason.message:'',reminders:reminders.status==='fulfilled'?reminders.value:null,reminderError:reminders.status==='rejected'?reminders.reason.message:''};
 }
 async function open(id){
  if(disposed||state?.busy)return;
  opener=dialog.open?opener:document.activeElement;controller?.abort();controller=new AbortController();const signal=controller.signal,token=++generation;
  state={id,loading:true,entries:[],mode:'view',timezone:'Asia/Shanghai'};
  dialog.querySelector('#plan-title').textContent='核查已保存安排';dialog.querySelector('.mini-label').textContent='个人时间';
  if(!dialog.open)dialog.showModal();render();
  try{
   const result=await snapshot(id,signal);if(disposed||token!==generation)return;
   const intent=pending.get(id);
   if(intent){Object.assign(state,result,{entry:result.entry||intent.entry,uncertain:true});await reconcile(intent,result);}
   else{
    if(!result.entry)throw new Error('本次日程中未找到这项安排，可能已取消。');
    Object.assign(state,result);state.draft={title:result.entry.title,...intervalForm(result.entry)};
    state.draft.start=result.entry.start_at.replace(/(?:Z|[+-]\d{2}:\d{2})$/,'');
    state.draft.end=result.entry.end_at.replace(/(?:Z|[+-]\d{2}:\d{2})$/,'');
   }
  }catch(cause){if(disposed||token!==generation)return;state.error=cause.message;}
  finally{if(!disposed&&token===generation){state.loading=false;render();}}
 }
 async function reconcile(intent,result){
  const s=state;if(!s)return;
  const expectedRevision=intent.action==='save'?intent.payload?.item_revision:undefined;
  const revisionReached=expectedRevision===undefined||result.entry?.item_revision===expectedRevision;
  const targetReached=intent.action==='remove'?(!result.entry||result.entry.status==='cancelled'):result.entry&&matchesScheduleChange(result.entry,intent.entry,intent.payload)&&revisionReached;
  const acceptedRevision=intent.action==='save'&&Number.isSafeInteger(intent.payload?.item_revision)&&intent.payload.item_revision!==intent.entry.item_revision;
  const retiring=intent.action==='remove'||intent.timeChanged||acceptedRevision;
  const unresolved=result.reminders?.some(r=>!['cancelled','submitted'].includes(r.status));
  if(result.dataMode!==intent.dataMode||!targetReached||result.reminderError||(retiring&&unresolved)){
   s.uncertain=true;s.formError='提交结果仍待核查，暂不能再次保存或取消。请使用“核查保存结果”重新读取；不会自动重发。';return;
  }
  pending.delete(intent.entry.id);s.uncertain=false;
  s.success=intent.action==='remove'?'已核查：这项安排已不在有效日程中。':'修改已保存，并已重新读取核查。';
  s.afterNote=retiring?'本次读取未发现仍在等待处理或处理失败的关联提醒。':'起止时刻未变，旧提醒保留。';
  onChanged();
 }
 async function submit(action){
  const s=state;if(!s||s.busy||s.uncertain||s.refreshRequired||!s.ack||s.success)return;
  if(action==='save'&&!s.preview)return;
  if(block(s)||(action==='save'&&scheduleEditBlock(s.entry,s.item)))return;
  const intent={action,entry:s.entry,dataMode:s.dataMode,timeChanged:s.preview?.timeChanged,payload:action==='save'?Object.fromEntries(Object.entries(s.preview).filter(([key])=>key!=='timeChanged')):null};
  s.busy=true;s.formError='';render();let sent=false;
  try{
   const current=await snapshot(s.id);
   if(disposed||state!==s)return;
   if(current.dataMode!==s.dataMode||!current.entry||!sameScheduleSnapshot(current.entry,s.entry)||block(current)||(action==='save'&&scheduleEditBlock(current.entry,current.item))){
    s.refreshRequired=true;throw new Error('日程、关联事项或提醒状态已变化，请重新读取并再次核对；没有提交。');
   }
   pending.set(s.id,intent);sent=true;
   if(action==='save')await api.updateSchedule(s.entry,intent.payload);else await api.cancelSchedule(s.id);
   if(disposed||state!==s)return;
   s.uncertain=true;await reconcile(intent,await snapshot(s.id));
  }catch(cause){
   if(disposed||state!==s)return;
   if(!sent){s.formError=cause.message;}
   else if([400,401,403,404,409,422].includes(cause.status)){
    pending.delete(s.id);s.ack=false;
    s.refreshRequired=cause.status===409||cause.status===404;
    s.formError=cause.status===409?'事项版本已变化（409），请重新读取后再次核对。':`未能${action==='save'?'保存修改':'取消安排'}：${cause.message}`;
   }else{
    s.uncertain=true;
    try{await reconcile(intent,await snapshot(s.id));}catch{s.formError='提交结果未知，请核查保存结果，勿重复提交。';}
   }
  }finally{if(!disposed&&state===s){s.busy=false;render();content().querySelector('[role=alert],.schedule-write-success')?.focus({preventScroll:true});}}
 }
 dialog.addEventListener('click',event=>{
  if(!state||state.loading||state.busy)return;const target=event.target.closest('[data-schedule-review]');if(!target||target.disabled)return;
  const action=target.dataset.scheduleReview;
  if(action==='save'||action==='remove'){void submit(action);return;}
  if(action==='refresh'){void open(state.id);return;}
  if(action==='done'){dialog.close();navigate('#calendar');return;}
  if(action==='item'&&state.entry?.item_id){const id=state.entry.item_id;dialog.close();navigate('#inbox/'+encodeURIComponent(id));return;}
  if(state.uncertain||state.refreshRequired)return;
  capture();state.formError='';state.preview=null;state.ack=false;state.mode=action==='cancel'?'cancel':'edit';render();
 },{signal:lifetime.signal});
 dialog.addEventListener('input',event=>{
  if(!state||state.busy||state.uncertain)return;
  if(event.target.matches('[data-schedule-ack]')){state.ack=event.target.checked;const action=dialog.querySelector('[data-schedule-review=save],[data-schedule-review=remove]');if(action)action.disabled=!state.ack;}
  else if(event.target.closest('#schedule-review-form')){capture();state.ack=false;state.preview=null;dialog.querySelector('.schedule-change-preview')?.remove();}
 },{signal:lifetime.signal});
 dialog.addEventListener('submit',event=>{
  if(event.target.id!=='schedule-review-form'||!state)return;event.preventDefault();if(state.busy||state.uncertain||state.refreshRequired)return;capture();state.ack=false;
  try{state.preview=prepareScheduleChange(state.entry,state.draft,state.item);state.formError='';}catch(cause){state.preview=null;state.formError=cause.message;}
  render();
 },{signal:lifetime.signal});
 dialog.addEventListener('cancel',event=>{if(state?.busy)event.preventDefault();},{signal:lifetime.signal});
 dialog.addEventListener('close',()=>{if(!state)return;state=null;generation++;controller?.abort();if(opener?.isConnected)opener.focus({preventScroll:true});},{signal:lifetime.signal});
 return {open,isSaving:()=>Boolean(state?.busy),dispose(){disposed=true;state=null;generation++;controller?.abort();lifetime.abort();}};
}
