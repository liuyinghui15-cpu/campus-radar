import { canAccept, existingAcceptance, confirmedOverlaps, localWithOffset, validInterval, intervalForm, offsetAt, zonedParts, weekDays, calendarSegments } from '../personal-time';
import { settingsMenu } from './connection-settings.js';

/** API-only personal time controller; the approved fixture renderer remains intact. */
export function createPersonalTime({api,main,dialog,getCapabilities,getReference,getPage,heading,notify,navigate,e,icon,isFixture,isChecking=()=>false,getApiError=()=>'',inspectSaved}){
 const lifetime=new AbortController();
 let disposed=false,loading=false,loaded=false,error='',generation=0,weekOffset=0;
 let entries=[],calendarItems=[],preferences=null,draft=null,prefSaving=false,prefMessage='';
 let plan=null,planGeneration=0,opener=null;
 const ready=()=>getCapabilities()?.features.schedule==='ready';
 const timezone=()=>preferences?.timezone||'Asia/Shanghai';
 const clock=value=>new Intl.DateTimeFormat('zh-CN',{timeZone:timezone(),month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value));
 const label=type=>({course:'课程',personal:'个人安排',accepted_item:'已确认事项'})[type]||'安排';
 const button=(action,text,kind='secondary',extra='')=>`<button type="button" class="${kind}" data-pt-action="${action}" ${extra}>${text}</button>`;
 const repaint=()=>{if(!disposed&&['calendar','settings'].includes(getPage()))renderPage(getPage());};
 const clone=value=>JSON.parse(JSON.stringify(value));
 function toDraft(value){return {interests:value.interests.join('，'),goals:value.goals.join('，'),background:value.background_text,buffer:String(value.commute_buffer_minutes),timezone:value.timezone,quiet:value.quiet_hours.enabled,quietStart:value.quiet_hours.start,quietEnd:value.quiet_hours.end,intervals:value.available_intervals.map(intervalForm)};}
 async function load(){
  if(loading||!ready())return;
  const version=++generation;loading=true;error='';repaint();
  try{
   const [prefs,schedules,result]=await Promise.all([api.preferences(),api.schedule(),api.list('')]);
   if(disposed||version!==generation)return;
   preferences=prefs;entries=schedules;calendarItems=result.items;loaded=true;if(!draft)draft=toDraft(prefs);
  }catch(cause){if(!disposed&&version===generation)error=cause.message;}
  finally{if(!disposed&&version===generation){loading=false;repaint();}}
 }
 function renderPage(page){
  const statusShell=content=>`<section class="page personal-time">${heading(page==='calendar'?'日程':'设置')}${page==='settings'?`<div class="settings-grid">${settingsMenu()}<section class="settings-section">${content}</section></div>`:content}</section>`;
  if(!ready()){const failure=getApiError();main.innerHTML=statusShell(`<div class="empty" role="${failure?'alert':'status'}">${failure?e(failure):isChecking()?'正在检查可用功能…':'当前后端尚未开放个人时间功能，暂不能读取或保存。'}${failure?'<button class="secondary" data-api-retry>重新检查</button>':''}</div>`);return;}
  if(!loaded&&!loading&&!error){void load();return;}
  if(!loaded){main.innerHTML=statusShell(`<div class="empty" role="${error?'alert':'status'}">${e(error||'正在读取个人时间…')}${error?button('reload','重新读取','text-link'):''}</div>`);return;}
  if(page==='calendar')renderCalendar();else renderPreferences();
 }
 function renderCalendar(){
  const days=weekDays(getReference(),weekOffset,timezone()),segments=calendarSegments(entries,days,timezone());
  const startHour=Math.min(8,...segments.map(segment=>Math.floor(segment.start))),endHour=Math.max(21,...segments.map(segment=>Math.ceil(segment.end)));
  const pending=calendarItems.filter(item=>!entries.some(entry=>entry.item_id===item.id&&entry.status!=='cancelled'));
  const referenceDay=zonedParts(getReference(),timezone()).key;
  main.innerHTML=`<section class="page calendar-page personal-time">${heading('日程')}<div class="calendar-toolbar pt-calendar-toolbar"><div class="calendar-month">${Number(days[0].slice(0,4))} 年 ${Number(days[0].slice(5,7))} 月 <span>${e(days[0])} — ${e(days[6])}</span></div><div class="pt-toolbar">${button('previous-week','←','secondary','aria-label="上一周"')}${button('reference-week',isFixture()?'参照周':'本周')}${button('next-week','→','secondary','aria-label="下一周"')}${button('manual','添加安排','primary')}${button('reload','刷新')}</div></div>${error?`<p class="pt-error" role="alert">${e(error)}</p>`:''}<div class="calendar-layout"><aside class="unscheduled"><div class="task-list-heading"><h2>待安排</h2><span>${pending.length}</span></div><p class="task-list-description">事项截止与实际安排分别显示</p>${pending.map(item=>`<button class="task-mini" data-pt-action="${canAccept(item)?'preview':'detail'}" data-id="${e(item.id)}"><span class="task-checkbox"></span><div><h3>${e(item.title)}</h3><span>${e(item.due?'截止 '+item.due:item.date)}</span><span class="task-category">${e(item.category)}${!canAccept(item)?' · 查看原文核对':''}</span></div></button>`).join('')||'<p class="quiet-note">当前没有待安排事项。</p>'}<div class="calendar-note">${icon('circle')}<p>先预览，再确认。<br>截止任务不会自动占用时段。<br>提醒与报名尚未开放。</p></div></aside><div class="week-scroll"><div class="week"><div class="week-head"><div class="calendar-timezone">${e(timezone())}</div>${days.map((day,index)=>`<div class="day-head ${day===referenceDay?'today':''}">周${'一二三四五六日'[index]}<strong>${Number(day.slice(8))}</strong></div>`).join('')}</div><div class="all-day-row"><span>截止</span>${days.map(day=>`<div>${calendarItems.filter(item=>item.dueAt&&zonedParts(item.dueAt,timezone()).key===day).map(item=>`<button class="deadline-chip ${item.rawKind==='learning_task'?'task':''}" data-pt-action="detail" data-id="${e(item.id)}">${e(clock(item.dueAt))} ${item.rawKind==='activity'?'报名截止':'截止'} · ${e(item.title)}</button>`).join('')}</div>`).join('')}</div><div class="week-body" style="height:${(endHour-startHour)*44}px"><div class="hour-lines">${Array.from({length:endHour-startHour},(_,index)=>`<div class="hour-line"><span>${String(index+startHour).padStart(2,'0')}:00</span></div>`).join('')}</div><div class="day-columns">${days.map((_,index)=>`<div class="day-column">${segments.filter(segment=>segment.day===index).map(segment=>`<button class="calendar-event ${segment.entry.entry_type==='course'?'course':'accepted'}" style="top:${(segment.start-startHour)*44}px;height:${Math.max(28,(segment.end-segment.start)*44)}px;left:calc(${segment.lane/segment.lanes*100}% + 4px);right:auto;width:calc(${100/segment.lanes}% - 8px)" data-pt-action="entry" data-id="${e(segment.entry.id)}" title="${e(segment.entry.title)} · ${e(clock(segment.entry.start_at))} — ${e(clock(segment.entry.end_at))}"><strong>${e(segment.entry.title)}</strong><small>${e(label(segment.entry.entry_type))} · ${segment.entry.status==='tentative'?'暂定':'已确认'}<br>${e(clock(segment.entry.start_at))} — ${e(clock(segment.entry.end_at))}</small></button>`).join('')}</div>`).join('')}</div></div></div></div></div><div class="calendar-legend"><span class="course-dot">课程</span><span class="accepted-dot">个人与已确认安排</span><span>${e(timezone())}</span></div></section>`;
 }
 function timeFields(prefix,value){return `<div class="pt-time-pair"><label>开始时间<input name="${prefix}start" type="datetime-local" required value="${e(value.start)}"></label><label>开始 UTC 偏移<input name="${prefix}offset" required pattern="[+-][0-9]{2}:[0-9]{2}" placeholder="+08:00" value="${e(value.offset)}"></label><label>结束时间<input name="${prefix}end" type="datetime-local" required value="${e(value.end)}"></label><label>结束 UTC 偏移<input name="${prefix}endOffset" required pattern="[+-][0-9]{2}:[0-9]{2}" placeholder="+08:00" value="${e(value.endOffset)}"></label></div>`;}
 function renderPreferences(){
  main.innerHTML=`<section class="page personal-time">${heading('设置')}<div class="settings-grid">${settingsMenu()}<form id="pt-preferences" class="settings-section personal-time-form"><h2>个人偏好</h2><p class="quiet-note">这些资料用于后续个人建议。提醒与模型尚未接入。</p><fieldset ${prefSaving?'disabled':''}><label class="pt-field">兴趣<input name="interests" value="${e(draft.interests)}" placeholder="用逗号分隔"></label><label class="pt-field">目标<input name="goals" value="${e(draft.goals)}" placeholder="用逗号分隔"></label><label class="pt-field">个人背景<textarea name="background" rows="3">${e(draft.background)}</textarea></label><div class="pt-time-pair"><label>日历时区<input name="timezone" required value="${e(draft.timezone)}" placeholder="Asia/Shanghai"></label><label>通勤缓冲（分钟）<input name="buffer" type="number" min="0" max="1440" step="1" required value="${e(draft.buffer)}"></label></div><p class="quiet-note">缓冲是个人预留时间，不代表真实路线耗时。</p><div class="setting-row"><label><input name="quiet" type="checkbox" ${draft.quiet?'checked':''}> 安静时段</label></div><div class="pt-time-pair"><label>开始<input name="quietStart" type="time" required value="${e(draft.quietStart)}"></label><label>结束<input name="quietEnd" type="time" required value="${e(draft.quietEnd)}"></label></div><p class="quiet-note">支持跨夜时段；当前仅保存偏好，尚未启用通知。</p><div class="section-top"><h3>可用时间</h3>${button('add-interval','添加时段','text-link')}</div>${draft.intervals.map((interval,index)=>`<fieldset class="pt-interval"><legend>时段 ${index+1}</legend>${timeFields(`i${index}-`,interval)}${button('remove-interval','移除此时段','text-link',`data-index="${index}"`)}</fieldset>`).join('')}<div class="pt-form-actions"><button class="primary" type="submit">${prefSaving?'正在保存…':'保存偏好'}</button></div></fieldset><p id="pt-preference-message" class="quiet-note" role="status">${e(prefMessage)}</p></form></div></section>`;
 }
 function capturePreferences(form){
  const values=new FormData(form),get=name=>String(values.get(name)||'');
  return {interests:get('interests'),goals:get('goals'),background:get('background'),buffer:get('buffer'),timezone:get('timezone'),quiet:values.has('quiet'),quietStart:get('quietStart'),quietEnd:get('quietEnd'),intervals:draft.intervals.map((_,index)=>({start:get(`i${index}-start`),end:get(`i${index}-end`),offset:get(`i${index}-offset`),endOffset:get(`i${index}-endOffset`)}))};
 }
 async function savePreferences(form){
  if(prefSaving)return;draft=capturePreferences(form);prefMessage='';
  try{
   new Intl.DateTimeFormat('zh-CN',{timeZone:draft.timezone}).format();
   const intervals=draft.intervals.map(interval=>({start_at:localWithOffset(interval.start,interval.offset),end_at:localWithOffset(interval.end,interval.endOffset)}));
   if(intervals.some(interval=>!validInterval(interval.start_at,interval.end_at)))throw new Error('可用时间的结束必须晚于开始');
   const split=value=>value.split(/[,，\n]/).map(word=>word.trim()).filter(Boolean);
   const value={interests:split(draft.interests),goals:split(draft.goals),background_text:draft.background,commute_buffer_minutes:Number(draft.buffer),timezone:draft.timezone,available_intervals:intervals,quiet_hours:{enabled:draft.quiet,start:draft.quietStart,end:draft.quietEnd}};
   prefSaving=true;renderPreferences();const saved=await api.savePreferences(value);if(disposed)return;
   preferences=saved;draft=toDraft(saved);prefMessage='偏好已保存。提醒尚未启用。';
  }catch(cause){if(!disposed)prefMessage='保存未成功确认：'+cause.message+'。编辑内容已保留。';}
  finally{prefSaving=false;repaint();}
 }
 function openDialog(title){
  opener=document.activeElement;dialog.querySelector('.mini-label').textContent='个人时间';dialog.querySelector('#plan-title').textContent=title;
  if(!dialog.open)dialog.showModal();
 }
 const saveNote=()=>isFixture()?'保存到当前合成数据库；不会报名或发送提醒。':'仅保存个人安排；不会报名或发送提醒。';
 function planMessage(){
  if(!plan)return '';
  if(plan.success)return `<p class="pt-success" role="status">${e(plan.success)}</p>${button('open-calendar','查看日程','primary')}`;
  if(plan.loading)return '<p role="status">正在核对当前事项与已确认安排…</p>';
  if(plan.loadError)return `<p class="pt-error" role="alert">${e(plan.loadError)}</p>${button('refresh-plan','重新读取','secondary')}`;
  if(plan.existing)return `<p role="status">此事项已有安排。${plan.existing.item_revision!==plan.item.revision?'来源版本已变化，后续需核对变更；本轮不覆盖或重复创建。':''}</p>${button('open-calendar','查看日程','primary')}`;
  return '';
 }
 function renderPlan(){
  if(!plan)return;
  const content=dialog.querySelector('#plan-content'),message=planMessage();
  dialog.querySelector('[data-close=plan]').disabled=plan.saving;
  if(message){content.innerHTML=message;return;}
  if(plan.kind==='manual'){
   content.innerHTML=`<form id="pt-manual" class="personal-time-form"><fieldset ${plan.saving||plan.uncertain?'disabled':''}><label class="pt-field">安排类型<select name="type"><option value="course" ${plan.manual.type==='course'?'selected':''}>课程</option><option value="personal" ${plan.manual.type==='personal'?'selected':''}>个人安排</option></select></label><label class="pt-field">名称<input name="title" required maxlength="300" value="${e(plan.manual.title)}"></label>${timeFields('',plan.manual)}<p class="quiet-note">按明确的 UTC 偏移保存，周历按 ${e(timezone())} 展示。</p><button type="submit" class="primary" ${plan.uncertain?'disabled':''}>${plan.saving?'正在保存…':'确认保存安排'}</button></fieldset></form>`;
  }else{
   const overlaps=confirmedOverlaps(plan.entries,plan.item.start,plan.item.end);
   content.innerHTML=`<div class="plan-item-title">${e(plan.item.title)}</div><div class="plan-facts">${e(clock(plan.item.start))} — ${e(clock(plan.item.end))}<br>${e(plan.item.venue||'地点未知')}<br>来源版本 ${plan.item.revision}</div><p class="plan-warning">${overlaps.length?'与已确认安排重叠：'+e(overlaps.map(entry=>entry.title).join('、')):'尚未确认课表覆盖完整，不能保证无冲突。'}</p>${plan.item.review.map(reason=>`<p class="quiet-note">${e(reason)}</p>`).join('')}<p class="quiet-note">资格仍需核查。${e(saveNote())}</p><label class="plan-check"><input id="pt-acknowledge" type="checkbox" ${plan.ack?'checked':''} ${plan.saving||plan.refreshRequired||plan.uncertain?'disabled':''}>我已核对上述提示，确认保存这项安排。</label><button class="primary" data-pt-action="confirm" ${!plan.ack||plan.saving||plan.refreshRequired||plan.uncertain?'disabled':''}>${plan.saving?'正在保存…':'确认加入日程'}</button>`;
  }
  content.insertAdjacentHTML('beforeend',`${plan.error?`<p class="pt-error" role="alert">${e(plan.error)}</p>`:''}${plan.refreshRequired?button('refresh-plan','读取最新版本并重新确认'):''}${plan.uncertain?button('verify-save','仅核查保存结果'):''}<p class="quiet-note">${e(saveNote())}</p>`);
 }
 async function preview(id){
  if(!ready()){notify('日程保存暂未开放');return;}
  if(plan?.saving)return;
  const token=++planGeneration;plan={kind:'accepted',id,token,loading:true,saving:false,ack:false};openDialog('预览安排');renderPlan();
  try{
   const [item,schedules,prefs]=await Promise.all([api.detail(id),api.schedule(),api.preferences()]);
   if(disposed||!dialog.open||plan?.token!==token)return;
   preferences=prefs;
   if(!canAccept(item))throw new Error('事项不是可确认的有效活动，或起止时间/版本尚未明确。请核查原文。');
   plan.item=item;plan.entries=schedules;plan.existing=existingAcceptance(schedules,item);
  }catch(cause){if(!disposed&&plan?.token===token)plan.loadError=cause.message;}
  finally{if(!disposed&&plan?.token===token){plan.loading=false;renderPlan();}}
 }
 function manual(){
  if(!ready()||plan?.saving)return;
  const day=weekOffset===0?zonedParts(getReference(),timezone()).key:weekDays(getReference(),weekOffset,timezone())[0];
  const offset=offsetAt(day+'T12:00:00Z',timezone());
  plan={kind:'manual',token:++planGeneration,saving:false,manual:{type:'course',title:'',start:day+'T09:00',end:day+'T10:00',offset,endOffset:offset}};
  openDialog('添加安排');renderPlan();
 }
 function sameRequest(entry,payload){return entry.status==='confirmed'&&entry.entry_type===payload.entry_type&&entry.title===payload.title&&Date.parse(entry.start_at)===Date.parse(payload.start_at)&&Date.parse(entry.end_at)===Date.parse(payload.end_at)&&(payload.entry_type!=='accepted_item'||(entry.item_id===payload.item_id&&entry.item_revision===payload.item_revision));}
 function findSaved(schedules,payload){return schedules.find(entry=>sameRequest(entry,payload));}
 function successful(entry,text='安排已保存。'){
  entries=[...entries.filter(value=>value.id!==entry.id),entry];plan.success=text;plan.saving=false;plan.uncertain=false;renderPlan();repaint();
 }
 async function verifySave(){
  if(!plan?.payload||plan.saving)return;const token=plan.token;plan.saving=true;renderPlan();
  try{const schedules=await api.schedule();if(disposed||plan?.token!==token)return;const found=findSaved(schedules,plan.payload);if(found)successful(found,'已查询到这项确认安排，请核查日程。');else plan.error='暂未查询到这项安排，结果仍未确认；请稍后再核查，勿重复提交。';}
  catch(cause){if(plan?.token===token)plan.error='暂时无法核查：'+cause.message;}
  finally{if(!disposed&&plan?.token===token){plan.saving=false;renderPlan();}}
 }
 async function save(manualForm){
  if(!plan||plan.saving||plan.uncertain||plan.refreshRequired||plan.success)return;
  let payload;
  try{
   if(plan.kind==='manual'){
    const values=new FormData(manualForm),get=name=>String(values.get(name)||'');
    plan.manual={type:get('type'),title:get('title'),start:get('start'),end:get('end'),offset:get('offset'),endOffset:get('endOffset')};
    const start=localWithOffset(plan.manual.start,plan.manual.offset),end=localWithOffset(plan.manual.end,plan.manual.endOffset);
    if(!validInterval(start,end)||!plan.manual.title.trim()||!['course','personal'].includes(plan.manual.type))throw new Error('请填写名称、有效类型，且结束时间必须晚于开始。');
    payload={entry_type:plan.manual.type,title:plan.manual.title.trim(),start_at:start,end_at:end,reminders:[]};
   }else{
    if(!plan.ack||!canAccept(plan.item))return;
    payload={entry_type:'accepted_item',title:plan.item.title,start_at:plan.item.start,end_at:plan.item.end,item_id:plan.item.id,item_revision:plan.item.revision,reminders:[]};
   }
  }catch(cause){plan.error=cause.message;renderPlan();return;}
  const token=plan.token;plan.payload=payload;plan.saving=true;plan.error='';renderPlan();let submitted=false;
  try{
   const schedules=await api.schedule();if(disposed||plan?.token!==token)return;
   const existing=payload.entry_type==='accepted_item'?existingAcceptance(schedules,plan.item):findSaved(schedules,payload);
   if(existing){if(payload.entry_type==='accepted_item'){plan.existing=existing;plan.saving=false;renderPlan();}else successful(existing,'已存在相同安排，没有重复创建。');return;}
   submitted=true;const entry=await api.createSchedule(payload);if(disposed||plan?.token!==token)return;
   if(!sameRequest(entry,payload))throw new Error('保存响应与提交内容不一致');
   successful(entry);
  }catch(cause){
   if(disposed||plan?.token!==token)return;
   if(cause.status===409&&plan.kind==='accepted'){plan.refreshRequired=true;plan.ack=false;plan.error='事项已更新或取消，请读取最新版本后重新确认。';}
   else if(submitted&&!(cause.status>=400&&cause.status<500)){
    plan.uncertain=true;plan.error='保存结果未确认，请先核查日程，不要直接重复提交。';
    try{const schedules=await api.schedule();if(disposed||plan?.token!==token)return;const found=findSaved(schedules,payload);if(found)successful(found,'已查询到这项确认安排，请核查日程。');}catch{}
   }else plan.error='未能保存：'+cause.message+'。内容已保留。';
  }finally{if(!disposed&&plan?.token===token){plan.saving=false;renderPlan();}}
 }
 function inspectEntry(id){
  const entry=entries.find(value=>value.id===id);if(!entry||plan?.saving)return;
  if(inspectSaved){void inspectSaved(id);return;}
  plan={token:++planGeneration,saving:false};openDialog(label(entry.entry_type));
  dialog.querySelector('#plan-content').innerHTML=`<div class="plan-item-title">${e(entry.title)}</div><div class="plan-facts">${e(clock(entry.start_at))} — ${e(clock(entry.end_at))}<br>${e(timezone())}<br>${entry.status==='confirmed'?'已确认':'暂定'}</div><p class="quiet-note">编辑、取消与提醒将在后续接入。</p>`;
 }
 const actions={reload:()=>{error='';void load();},'previous-week':()=>{weekOffset--;repaint();},'next-week':()=>{weekOffset++;repaint();},'reference-week':()=>{weekOffset=0;repaint();},manual,confirm:()=>void save(), 'refresh-plan':()=>void preview(plan.id),'verify-save':()=>void verifySave(),'open-calendar':()=>{dialog.close();navigate('#calendar');},'add-interval':()=>{try{const offset=offsetAt(getReference(),draft.timezone);draft.intervals.push({start:'',end:'',offset,endOffset:offset});}catch{prefMessage='请先填写有效的日历时区。';}renderPreferences();}};
 function handleClick(event){
  const target=event.target.closest('[data-pt-action]');if(!target)return;
  const action=target.dataset.ptAction;
  if(action==='preview')void preview(target.dataset.id);
  else if(action==='detail')navigate('#inbox/'+encodeURIComponent(target.dataset.id));
  else if(action==='entry')inspectEntry(target.dataset.id);
  else if(action==='remove-interval'){draft.intervals.splice(Number(target.dataset.index),1);renderPreferences();}
  else actions[action]?.();
 }
 main.addEventListener('click',handleClick,{signal:lifetime.signal});dialog.addEventListener('click',handleClick,{signal:lifetime.signal});
 main.addEventListener('input',event=>{const form=event.target.closest('#pt-preferences');if(form&&!prefSaving)draft=capturePreferences(form);},{signal:lifetime.signal});
 main.addEventListener('submit',event=>{if(event.target.id==='pt-preferences'){event.preventDefault();if(event.target.reportValidity())void savePreferences(event.target);}},{signal:lifetime.signal});
 dialog.addEventListener('change',event=>{if(event.target.id==='pt-acknowledge'&&plan){plan.ack=event.target.checked;const confirm=dialog.querySelector('[data-pt-action=confirm]');if(confirm)confirm.disabled=!plan.ack;}},{signal:lifetime.signal});
 dialog.addEventListener('submit',event=>{if(event.target.id==='pt-manual'){event.preventDefault();if(event.target.reportValidity())void save(event.target);}},{signal:lifetime.signal});
 dialog.addEventListener('cancel',event=>{if(plan?.saving)event.preventDefault();},{signal:lifetime.signal});
 dialog.addEventListener('close',()=>{planGeneration++;plan=null;dialog.querySelector('[data-close=plan]').disabled=false;if(opener?.isConnected)opener.focus({preventScroll:true});else main.focus({preventScroll:true});},{signal:lifetime.signal});
 return {renderPage,preview,refresh(){generation++;loading=false;loaded=false;void load();},canPreview:item=>ready()&&canAccept(item),isSaving:()=>Boolean(plan?.saving),dispose:()=>{disposed=true;generation++;planGeneration++;lifetime.abort();}};
}
