import { canSetReminder, prepareReminder, reminderDraftAt, matchesReminder, sameReminder } from '../reminder-settings';
import { reminderStatus, reminderChannel, deliveryLabel } from '../notifications';
import { validInstant } from '../personal-time';

/** Independent reminder dialog; scheduling, sending and source changes remain server-owned. */
export function createReminderControls({api,e,onChanged=()=>{},openItem=()=>{},configurePush=()=>{}}){
 const life=new AbortController(),records=new Map(),dialog=document.createElement('dialog');
 dialog.className='plan-dialog reminder-controls';dialog.id='reminder-dialog';dialog.setAttribute('aria-labelledby','reminder-title');
 document.body.append(dialog);
 let current=null,generation=0,controller=null,disposed=false,opener=null;
 const busy=()=>Boolean(current?.busy);
 const format=value=>new Intl.DateTimeFormat('zh-CN',{timeZone:current?.timezone||'Asia/Shanghai',year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value));
 const button=(action,label,disabled=false,kind='text-link',extra='')=>`<button type="button" class="${kind}" data-rc="${action}" ${disabled?'disabled':''} ${extra}>${label}</button>`;
 const choices=s=>s.entries.filter(entry=>entry.entry_type==='accepted_item'&&entry.item_id===s.id&&entry.item_revision===s.item.revision&&['confirmed','tentative'].includes(entry.status));
 function capture(){
  const form=dialog.querySelector('#reminder-form');if(!form||!current)return;
  const data=new FormData(form);current.draft=Object.fromEntries(['local','offset','channel','schedule'].map(k=>[k,String(data.get(k)||'')]));
 }
 function render(){
  const s=current;if(!s||disposed||!dialog.open)return;
  const locked=Boolean(s.busy||s.intent||s.refreshRequired),problem=Boolean(s.intent||s.refreshRequired||s.messageError);
  let body='';
  if(s.loading)body='<p role="status" class="quiet-note">正在核查事项、提醒和可用渠道…</p>';
  else if(s.error)body=`<p class="pt-error" role="alert">${e(s.error)}</p>${button('refresh','重新读取')}`;
  else{
   const eligible=canSetReminder(s.item),d=s.draft,entries=choices(s);
   body=`<h3 class="plan-item-title">${e(s.item.title)}</h3><p class="quiet-note">${s.dataMode==='fixture'?'合成演示数据 · 参照时间 '+e(format(s.reference)):'当前服务数据'} · ${e(s.timezone)} · 事项版本 ${s.item.revision}<br>提醒不会创建日程、报名或改变个人完成状态。</p>${s.scheduleError?`<p class="pt-error" role="status">关联日程暂无法核查：${e(s.scheduleError)}。仍可明确选择独立事项提醒。</p>`:''}`;
   body+=`<p class="quiet-note">事项中的时间请结合原文核对，已整理不代表本人已确认。</p>${s.item.review.map(reason=>`<p class="quiet-note">${e(reason)}</p>`).join('')}${button('item','查看事项与来源 ↗',s.busy)}`;
   if(eligible){
    body+=`<form id="reminder-form" class="personal-time-form"><fieldset ${locked?'disabled':''}><label class="pt-field">提醒关联<select name="schedule"><option value="">独立事项提醒，不占用日程时段</option>${entries.map(entry=>`<option value="${e(entry.id)}" ${d.schedule===entry.id?'selected':''}>${e(entry.title)} · ${e(format(entry.start_at))}</option>`).join('')}</select></label><label class="pt-field">提醒渠道<select name="channel"><option value="in_app" ${d.channel==='in_app'?'selected':''}>站内消息中心</option><option value="email" ${d.channel==='email'?'selected':''} ${s.caps.features.email_push==='ready'?'':'disabled'}>邮件${s.caps.features.email_push==='ready'?'':'（尚未开通）'}</option><option value="web_push" ${d.channel==='web_push'?'selected':''} ${s.hasPushDevice?'':'disabled'}>浏览器推送${s.hasPushDevice?'':'（需要有效订阅）'}</option></select></label>${s.caps.features.web_push==='ready'&&!s.hasPushDevice?button('push-settings','启用浏览器推送'):''}<div class="pt-time-pair"><label>提醒时间<input name="local" type="datetime-local" step="1" required value="${e(d.local)}"></label><label>UTC 偏移<input name="offset" required value="${e(d.offset)}" placeholder="+08:00"></label></div><div class="message-actions">${button('deadline','使用事项截止时间',!validInstant(s.item.dueAt)||Date.parse(s.item.dueAt)<=Date.parse(s.reference))}${button('before','开始前30分钟',!validInstant(s.item.start)||Date.parse(s.item.start)-1800000<=Date.parse(s.reference))}</div><p class="quiet-note">请核对所选时间。站内提醒写入消息中心；邮件和浏览器推送的送达状态需要另行核实。${s.prefs.quiet_hours.enabled?'你已设置安静时段，但当前提醒尚未按该偏好自动避让。':''}</p><button class="secondary" type="submit">预览提醒</button></fieldset></form>`;
   }else body+='<p class="pt-error" role="status">此事项已失效、存在待确认变更或版本无法核查，暂不能新建提醒。已有提醒可逐项核查。</p>';
   if(s.preview){const p=s.preview;body+=`<section class="schedule-change-preview" aria-label="提醒预览"><h3>提醒预览</h3><p>${e(reminderChannel(p.channel))} · ${e(format(p.due_at))}<br>${p.schedule_id?'关联已保存日程':'独立事项提醒，不新增日程'} · 事项版本 ${p.item_revision}</p><p class="quiet-note">确认后保存提醒。浏览器推送会尝试通知所有有效订阅，是否显示取决于设备权限与网络状态，不表示已经送达或已读。</p>${confirmation('create','确认保存提醒')}</section>`;}
   if(s.cancel){body+=`<section class="schedule-change-preview" aria-label="取消提醒预览"><h3>取消这条提醒</h3><p>${e(reminderChannel(s.cancel.channel))} · ${e(format(s.cancel.due_at))}</p><p>只取消这条等待处理或处理失败的提醒，保留事项、日程和其他提醒。已经开始处理或提交的消息无法撤回。</p>${confirmation('remove','确认取消提醒')}</section>`;}
   body+=`${s.message?`<p data-rc-feedback class="${problem?'pt-error':'quiet-note'}" role="${problem?'alert':'status'}" tabindex="-1">${e(s.message)}</p>`:''}<div class="message-actions">${button('refresh',s.intent?'仅核查操作结果':'重新读取',s.busy)}</div><h3 class="message-reminders-heading">此事项的提醒</h3><div class="reminder-settings-list">${s.reminders.map(r=>`<article class="reminder-row" data-rc-record="${e(r.id)}"><strong>${e(reminderChannel(r.channel))} · ${e(reminderStatus(r.status))}</strong><p>${e(format(r.due_at))} · 事项版本 ${r.item_revision}</p><p class="quiet-note">${r.schedule_id?'关联日程':'独立事项提醒'} · ${e(deliveryLabel(r))}</p>${button('cancel','取消这条提醒',locked||!['pending','failed'].includes(r.status),'text-link',`data-reminder-id="${e(r.id)}"`)}</article>`).join('')||'<p class="quiet-note">本次没有读取到此事项的提醒。</p>'}</div>`;
  }
  function confirmation(action,label){return `<label class="plan-check"><input type="checkbox" data-rc-ack ${s.ack?'checked':''} ${locked?'disabled':''}>我已核对这次${action==='create'?'提醒设置':'取消'}及其影响</label>${button(action,s.busy?'正在核查和提交…':label,locked||!s.ack,'primary')}`;}
  dialog.innerHTML=`<button class="dialog-close" data-rc="close" aria-label="关闭提醒设置" ${s.busy?'disabled':''}>×</button><span class="mini-label">个人提醒</span><h2 id="reminder-title" tabindex="-1">设置与核查提醒</h2><div class="reminder-content">${body}</div>`;
 }
 async function snapshot(id,signal){
  const timeout=AbortSignal.timeout(30000);signal=signal?AbortSignal.any([signal,timeout]):timeout;
  const [caps,sync]=await Promise.all([api.capabilitySnapshot(signal),api.syncStatus(signal)]);
  if(caps.data_mode!==sync.mode||!['fixture','real'].includes(sync.mode))throw new Error('提醒与服务数据模式不一致，请重新核查。');
  if(caps.features.notifications!=='ready'||caps.features.items!=='ready')throw new Error('当前服务尚未开放事项提醒管理。');
  const reference=sync.mode==='fixture'?sync.demo_reference_at:new Date().toISOString();
  if(!validInstant(reference))throw new Error('合成服务未提供有效演示参照时间。');
  const [item,prefs,reminders,schedules,hasPushDevice]=await Promise.all([api.detail(id,signal),api.preferences(signal),api.itemReminders(id,signal),
   caps.features.schedule==='ready'?api.schedule(signal).then(entries=>({entries})).catch(error=>({entries:[],error:error.message})):Promise.resolve({entries:[],error:'日程功能尚未开放'}),
   caps.features.web_push==='ready'?api.pushDevices(signal).then(devices=>devices.some(device=>device.status==='active')).catch(()=>false):false]);
  if(new Set(schedules.entries.map(e=>e.id)).size!==schedules.entries.length)throw new Error('日程列表含重复标识，暂不能核查。');
  return {id,item,prefs,reminders,entries:schedules.entries,scheduleError:schedules.error||'',caps,dataMode:sync.mode,reference,timezone:prefs.timezone,hasPushDevice};
 }
 function apply(s,data){
  Object.assign(s,data);s.loading=false;s.error='';
  if(!s.draft)s.draft={local:'',offset:reminderDraftAt(s.reference,s.timezone).offset,channel:'in_app',schedule:''};
 }
 function outcome(s,reminder){
  const messages={pending:'提醒已保存，并已重新读取核查。当前等待处理，送达情况未知。',submitted:'相同设置的提醒已提交，本次没有重复创建；送达情况须另行核查。',processing:'相同设置的提醒正在处理，本次没有重复创建。',cancelled:'相同设置的提醒已经取消，本次没有重新启用。可另选时间并重新预览。',failed:'相同设置的提醒已处理失败，本次没有重试发送。请核查服务状态。'};
  if(!Object.hasOwn(messages,reminder.status))return false;
  s.message=messages[reminder.status];s.messageError=false;s.intent=null;s.preview=null;s.cancel=null;s.ack=false;onChanged();return true;
 }
 function verify(s,data){
  const intent=s.intent;if(!intent)return;
  if(data.dataMode!==intent.dataMode)throw new Error('服务模式已变化，操作结果仍待核查。');
  if(intent.action==='create'){
   const matches=data.reminders.filter(r=>matchesReminder(r,intent.payload));
   if(matches.length===1&&outcome(s,matches[0]))return;
  }else{
   const record=data.reminders.find(r=>r.id===intent.reminder.id);
   if(record&&matchesReminder(record,intent.reminder)&&record.status==='cancelled'){
    s.intent=null;s.cancel=null;s.preview=null;s.ack=false;s.messageError=false;s.message='这条提醒已取消，并已重新读取核查。事项、日程和其他提醒未因本次操作改变。';onChanged();return;
   }
  }
  s.message='操作结果仍待核查，暂不能再次提交。请仅核查操作结果；不会自动重发。';
 }
 async function open(id){
  if(disposed||busy())return;opener=dialog.open?opener:document.activeElement;
  const s=records.get(id)||{id};records.set(id,s);current=s;const token=++generation;
  controller?.abort();controller=new AbortController();s.loading=true;s.error='';s.messageError=false;s.preview=null;s.cancel=null;s.ack=false;s.refreshRequired=false;
  if(!dialog.open)dialog.showModal();render();
  try{
   const data=await snapshot(id,controller.signal);if(disposed||token!==generation||current!==s)return;apply(s,data);
   if(s.intent)verify(s,data);
   else if(s.draft.schedule&&!choices(s).some(e=>e.id===s.draft.schedule)){s.draft.schedule='';s.message='原选日程已无法关联，已清除关联。请重新选择并预览。';}
  }catch(error){if(disposed||token!==generation)return;s.error=error.message;}
  finally{if(!disposed&&token===generation){s.loading=false;render();dialog.querySelector('#reminder-title')?.focus({preventScroll:true});}}
 }
 async function submit(action){
  const s=current;if(!s||s.busy||s.intent||s.refreshRequired||!s.ack||s.error)return;
  if(action==='create'&&!s.preview||action==='remove'&&!s.cancel)return;
  const intent={action,dataMode:s.dataMode,payload:s.preview,reminder:s.cancel};s.busy=true;s.message='';s.messageError=false;render();let sent=false;
  try{
   const fresh=await snapshot(s.id);if(disposed||current!==s)return;
   if(fresh.dataMode!==s.dataMode)throw new Error('服务模式已变化，请重新读取。');
   if(action==='create'){
    const payload=prepareReminder(fresh.item,s.draft,fresh.entries,fresh.caps,fresh.reference,fresh.hasPushDevice);
    if(!matchesReminder(payload,intent.payload)||fresh.scheduleError&&payload.schedule_id)throw new Error('事项版本、渠道或关联日程已变化，请重新读取。');
    if(payload.schedule_id){const old=s.entries.find(e=>e.id===payload.schedule_id),next=fresh.entries.find(e=>e.id===payload.schedule_id);if(!old||!next||JSON.stringify(old)!==JSON.stringify(next))throw new Error('关联日程已变化，请重新读取并核对。');}
    const existing=fresh.reminders.filter(r=>matchesReminder(r,payload));
    if(existing.length>1)throw new Error('相同设置存在重复记录，请核查。');
    if(existing.length===1){apply(s,fresh);if(!outcome(s,existing[0]))throw new Error('相同设置的提醒状态未知，请重新读取。');return;}
   }else{
    const record=fresh.reminders.find(r=>r.id===s.cancel.id);
    if(!record||!sameReminder(record,s.cancel)||!['pending','failed'].includes(record.status))throw new Error('提醒状态已变化，请重新读取，尚未提交取消。');
   }
   s.intent=intent;sent=true;
   if(action==='create')await api.createReminder(intent.payload);else await api.cancelReminder(intent.reminder.id);
   if(disposed||current!==s)return;const data=await snapshot(s.id);apply(s,data);verify(s,data);
  }catch(error){
   if(disposed||current!==s)return;s.messageError=true;
   if(!sent){s.refreshRequired=true;s.ack=false;s.message=error.message+' 请重新读取后再次预览。';}
   else if([400,401,403,404,409,422].includes(error.status)){
    s.intent=null;s.ack=false;s.refreshRequired=[404,409].includes(error.status);s.message=error.status===409?'事项版本、日程或提醒状态已变化（409），请重新读取并再次核对。':'服务拒绝这次操作：'+error.message;
   }else{
    try{const data=await snapshot(s.id);apply(s,data);verify(s,data);}catch{s.message='提交结果未知，请仅核查操作结果，勿重复提交。';}
   }
  }finally{if(!disposed&&current===s){s.busy=false;render();dialog.querySelector('[role=alert],[role=status]')?.focus({preventScroll:true});}}
 }
 dialog.addEventListener('click',event=>{
  const target=event.target.closest('[data-rc]'),s=current;if(!target||target.disabled||!s||s.busy)return;
  const action=target.dataset.rc;if(action==='close'){dialog.close();return;}if(action==='refresh'){void open(s.id);return;}
  if(action==='item'){const id=s.id;dialog.close();openItem(id);return;}
  if(action==='push-settings'){dialog.close();configurePush();return;}
  if(s.loading||s.error||s.intent||s.refreshRequired)return;
  if(action==='create'||action==='remove'){void submit(action);return;}
  capture();s.preview=null;s.cancel=null;s.ack=false;s.message='';s.messageError=false;
  if(action==='cancel'){const record=s.reminders.find(r=>r.id===target.dataset.reminderId);if(!record||!['pending','failed'].includes(record.status))return;s.cancel=record;}
  if(action==='deadline'||action==='before'){
   const value=action==='deadline'?s.item.dueAt:new Date(Date.parse(s.item.start)-1800000).toISOString();
   Object.assign(s.draft,reminderDraftAt(value,s.timezone));
  }
  render();
 },{signal:life.signal});
 dialog.addEventListener('input',event=>{
  const s=current;if(!s||s.busy||s.intent||s.refreshRequired)return;
  if(event.target.matches('[data-rc-ack]')){s.ack=event.target.checked;const button=dialog.querySelector('[data-rc=create],[data-rc=remove]');if(button)button.disabled=!s.ack;}
  else if(event.target.closest('#reminder-form')){capture();s.preview=null;s.cancel=null;s.ack=false;s.message='';s.messageError=false;dialog.querySelector('.schedule-change-preview')?.remove();dialog.querySelector('[data-rc-feedback]')?.remove();}
 },{signal:life.signal});
 dialog.addEventListener('submit',event=>{
  if(event.target.id!=='reminder-form')return;event.preventDefault();const s=current;if(!s||s.busy||s.intent||s.refreshRequired)return;capture();s.cancel=null;s.ack=false;
  try{s.preview=prepareReminder(s.item,s.draft,s.entries,s.caps,s.reference,s.hasPushDevice);s.message='';s.messageError=false;}catch(error){s.preview=null;s.messageError=true;s.message=error.message;}
  render();
 },{signal:life.signal});
 dialog.addEventListener('cancel',event=>{if(busy())event.preventDefault();},{signal:life.signal});
 dialog.addEventListener('close',()=>{generation++;controller?.abort();current=null;if(opener?.isConnected)opener.focus({preventScroll:true});},{signal:life.signal});
 return {open,dispose(){disposed=true;generation++;controller?.abort();life.abort();dialog.remove();records.clear();}};
}
