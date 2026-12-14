import { intervalForm, confirmedOverlaps } from '../personal-time';
import { prepareScheduleChange, scheduleUpdateState } from '../schedule-review';
import { reminderStatus, reminderChannel, deliveryLabel } from '../notifications';

/** Review-only dialog: no mutation transport until B's audited fixes land. */
export function createScheduleReview({api,dialog,e,navigate}){
 const lifetime=new AbortController();let state=null,generation=0,disposed=false,controller=null,opener=null;
 const content=()=>dialog.querySelector('#plan-content');
 const time=value=>new Intl.DateTimeFormat('zh-CN',{timeZone:state?.timezone||'Asia/Shanghai',year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value));
 const button=(action,text)=>`<button type="button" class="text-link" data-schedule-review="${action}">${text}</button>`;
 function capture(){
  const form=dialog.querySelector('#schedule-review-form');if(!form||!state)return;
  const data=new FormData(form);state.draft=Object.fromEntries(['title','start','end','offset','endOffset'].map(key=>[key,String(data.get(key)||'')]));
 }
 function render(){
  if(!state||disposed||!dialog.open)return;
  const s=state;
  if(s.loading){content().innerHTML='<p class="quiet-note" role="status">正在读取最新日程、关联事项与提醒…</p>';return;}
  if(s.error){content().innerHTML=`<p class="pt-error" role="alert">${e(s.error)}</p>${button('refresh','重新读取')}`;return;}
  const entry=s.entry;
  const updateState=scheduleUpdateState(entry,s.item);
  const updateNotice=({pending:'事项有待确认更新：当前版本高于原确认版本，请核对来源和变化。个人安排及提醒尚未更新。',unknown:'暂无法核实已确认日程对应的事项版本，请重新读取或查看来源。',inconsistent:'读取到的事项版本低于原确认版本，版本顺序异常，请重新核查。'})[updateState];
  const reminders=s.reminders?`<ul class="schedule-review-reminders">${s.reminders.map(r=>`<li>${e(reminderChannel(r.channel))} · ${e(reminderStatus(r.status))} · ${e(deliveryLabel(r))}</li>`).join('')||'<li>本次没有读取到关联提醒。</li>'}</ul>`:'';
  const header=`<h3 class="plan-item-title">${e(entry.title)}</h3><p class="plan-facts">${e(time(entry.start_at))} — ${e(time(entry.end_at))}<br>${e(s.timezone)} · ${entry.status==='confirmed'?'已确认':'暂定'}</p>${entry.item_id?`<p class="quiet-note">原确认版本 ${entry.item_revision??'未知'}；${s.item?'当前事项版本 '+s.item.revision:'关联事项待核查'}。</p>${button('item','查看关联事项与来源 ↗')}`:''}${s.itemError?`<p class="pt-error" role="alert">${e(s.itemError)}</p>`:''}${s.reminderError?`<p class="pt-error" role="alert">提醒暂无法核查：${e(s.reminderError)}</p>`:''}${reminders}`;
  let panel='';
  if(s.mode==='edit'){
   const d=s.draft;
   panel=`<form id="schedule-review-form" class="personal-time-form"><label class="pt-field">安排名称<input name="title" required maxlength="300" value="${e(d.title)}"></label><div class="pt-time-pair">${[['start','开始时间','datetime-local'],['offset','开始 UTC 偏移','text'],['end','结束时间','datetime-local'],['endOffset','结束 UTC 偏移','text']].map(([key,label,type])=>`<label>${label}<input name="${key}" type="${type}" required value="${e(d[key])}"></label>`).join('')}</div><button type="submit" class="secondary">预览修改</button></form>`;
  }
  if(s.preview){
   const p=s.preview,overlaps=confirmedOverlaps(s.entries.filter(value=>value.id!==entry.id),p.start_at,p.end_at);
   panel+=`<section class="schedule-change-preview" aria-label="修改前后对比"><h3>修改预览</h3><dl><dt>名称</dt><dd>${e(p.title)}</dd><dt>原时间</dt><dd>${e(time(entry.start_at))} — ${e(time(entry.end_at))}</dd><dt>预览时间</dt><dd>${e(time(p.start_at))} — ${e(time(p.end_at))}</dd></dl><p class="quiet-note">${p.timeChanged?'时间发生变化。':'起止时刻相同，仅名称或时间写法可能改变。'}${overlaps.length?' 与已确认安排重叠：'+e(overlaps.map(value=>value.title).join('、')):' 个人时间覆盖未必完整，不能保证无冲突。'}</p>${p.timeChanged?'<p class="quiet-note">未来确认改期时需核查旧提醒，并重新选择提醒时间。本次只预览，不会撤销或新建提醒。</p>':''}<button class="primary" disabled>保存修改暂未开放</button></section>`;
  }
  if(s.mode==='cancel')panel=`<section class="schedule-change-preview" aria-label="取消安排预览"><h3>取消预览</h3><p>如果后续确认取消，这项个人安排将从日历移除；原事项、来源和个人完成状态仍会保留。</p><p class="quiet-note">关联提醒需要同步核查。本次没有取消安排或提醒。</p><button class="primary" disabled>确认取消暂未开放</button></section>`;
  content().innerHTML=header+(updateNotice?`<p class="pt-error schedule-update-notice" role="status">${e(updateNotice)}</p>`:'')+`<div class="message-actions">${button('edit','预览改期')}${button('cancel','预览取消')}${button('refresh','重新读取')}</div>`+panel+`${s.formError?`<p class="pt-error" role="alert">${e(s.formError)}</p>`:''}<p class="quiet-note">日程修改暂未开放，可以先核对和预览；这里不会保存修改、取消安排或发送提醒。</p>`;
 }
 async function open(id){
  if(disposed)return;opener=dialog.open?opener:document.activeElement;controller?.abort();controller=new AbortController();const signal=controller.signal,token=++generation;
  state={id,loading:true,entries:[],mode:'view',timezone:'Asia/Shanghai'};
  dialog.querySelector('#plan-title').textContent='核查已保存安排';dialog.querySelector('.mini-label').textContent='个人时间';
  if(!dialog.open)dialog.showModal();render();
  try{
   const [caps,sync]=await Promise.all([api.capabilitySnapshot(signal),api.syncStatus(signal)]);
   if(disposed||token!==generation)return;
   if(caps.data_mode!==sync.mode)throw new Error('日程与服务数据模式不一致，请重新核查');
   if(caps.features.schedule!=='ready')throw new Error('当前服务尚未开放日程读取');
   const [entries,prefs]=await Promise.all([api.schedule(signal),api.preferences(signal)]);
   if(disposed||token!==generation)return;
   const entry=entries.find(value=>value.id===id);if(!entry)throw new Error('本次日程中未找到这项安排，可能已取消。');
   state.entry=entry;state.entries=entries;state.timezone=prefs.timezone;state.draft={title:entry.title,...intervalForm(entry)};
   const [item,reminders]=await Promise.allSettled([entry.item_id?api.detail(entry.item_id,signal):Promise.resolve(null),caps.features.notifications==='ready'?api.reminders(id,signal):Promise.reject(new Error('当前服务尚未开放关联提醒读取'))]);
   if(disposed||token!==generation)return;
   if(item.status==='fulfilled')state.item=item.value;else state.itemError=item.reason.message;
   if(reminders.status==='fulfilled')state.reminders=reminders.value;else state.reminderError=reminders.reason.message;
  }catch(cause){if(disposed||token!==generation)return;state.error=cause.message;}
  finally{if(!disposed&&token===generation){state.loading=false;render();}}
 }
 dialog.addEventListener('click',event=>{
  if(!state||state.loading)return;const target=event.target.closest('[data-schedule-review]');if(!target)return;
  const action=target.dataset.scheduleReview;
  if(action==='refresh'){void open(state.id);return;}
  if(action==='item'&&state.entry?.item_id){const id=state.entry.item_id;dialog.close();navigate('#inbox/'+encodeURIComponent(id));return;}
  capture();state.formError='';state.preview=null;state.mode=action==='cancel'?'cancel':'edit';render();
 },{signal:lifetime.signal});
 dialog.addEventListener('submit',event=>{
  if(event.target.id!=='schedule-review-form'||!state)return;event.preventDefault();capture();
  try{state.preview=prepareScheduleChange(state.entry,state.draft,state.item);state.formError='';}catch(cause){state.preview=null;state.formError=cause.message;}
  render();
 },{signal:lifetime.signal});
 dialog.addEventListener('close',()=>{if(!state)return;state=null;generation++;controller?.abort();if(opener?.isConnected)opener.focus({preventScroll:true});},{signal:lifetime.signal});
 return {open,dispose(){disposed=true;state=null;generation++;controller?.abort();lifetime.abort();}};
}
