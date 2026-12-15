import { settingsMenu } from './connection-settings.js';
import { notificationKind, reminderStatus, reminderChannel, deliveryLabel } from '../notifications';

/** API-only centre. Opening a message/item never marks it read. */
export function createMessageCenter({api,main,e,heading,openItem,openReminders}){
 const life=new AbortController(),phases=new Map(),receipts=new Map();
 let active=false,disposed=false,generation=0,epoch=0,controller=null,loading=false,checked=false;
 let caps=null,snapshot=null,notifications=null,reminders=null,notesError='',reminderError='',pageError='',unreadOnly=false;
 const usable=()=>caps?.features.notifications==='ready'&&!pageError;
 const visible=()=>notifications?.items.filter(item=>!unreadOnly||item.read_at===null)||[];
 const time=value=>value?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value))+' · Asia/Shanghai':'时间未知';
 const resultError=result=>result.status==='rejected'?result.reason.message:'';
 const phase=id=>phases.get(id)||{state:'idle',message:''};
 function paint(focusKey){
  if(!active||disposed)return;
  const list=visible(),unread=notifications?.items.filter(item=>item.read_at===null).length;
  const stale=loading||Boolean(notesError||pageError);
  const button=(attrs,text,disabled=false)=>`<button type="button" class="text-link" ${attrs} ${disabled?'disabled':''}>${text}</button>`;
  main.innerHTML=`<section class="page message-center">${heading('消息中心')}<div class="settings-grid">${settingsMenu('notifications')}<section class="settings-section" aria-label="通知和提醒"><div class="section-top"><h2>通知与提醒</h2><button class="secondary" data-messages-refresh ${loading?'disabled':''}>${loading?'正在读取…':'刷新'}</button></div>${pageError?`<p class="pt-error" role="alert">${e(pageError)}</p>`:''}${caps?`<p class="quiet-note">${caps.data_mode==='fixture'?'合成演示数据，不代表真实通知。':'当前服务数据。'}${snapshot?.demo_reference_at?' 演示参照：'+e(snapshot.demo_reference_at):''} 打开消息不会自动标为已读。</p>`:''}${loading?'<p class="quiet-note" role="status">正在核查消息和提醒状态…</p>':''}${checked&&!usable()&&!pageError?'<p class="quiet-note">当前服务尚未开放消息中心。</p>':''}${notesError?`<p class="pt-error" role="alert">通知读取失败：${e(notesError)}${notifications?'。以下仅为上次快照，当前状态待核查。':''}</p>`:''}<div class="messages-toolbar"><label><input type="checkbox" data-messages-unread ${unreadOnly?'checked':''}> 仅看未读</label>${notifications?`<span class="quiet-note">${stale?'上次读取：':'本次读取：'}${notifications.items.length} 条，${unread} 条未读${notifications.total>notifications.items.length?' · 还有未加载的消息':''}</span>`:''}</div><div class="notification-list">${notifications?list.map(item=>{
   const status=phase(item.id),busy=['saving','checking'].includes(status.state),locked=busy||status.state==='uncertain';
   return `<article class="notification-row" data-notification-id="${e(item.id)}"><p class="quiet-note notification-kind">${e(notificationKind(item.kind))}</p><div class="section-top"><h3>${e(item.title||'未命名通知')}</h3><span class="tag">${stale?'上次：':''}${item.read_at?'已读':'未读'}</span></div><p class="notification-body">${e(item.body)}</p><p class="quiet-note">${e(time(item.created_at))}${item.read_at?' · 已读于 '+e(time(item.read_at)):''}</p><div class="message-actions">${item.item_id?button(`data-message-open="${e(item.item_id)}"`,'查看事项与来源 ↗'): '<span class="quiet-note">此通知没有关联事项。</span>'}${!item.read_at?button(`data-message-read="${e(item.id)}"`,busy?'正在核查…':'标为已读',locked||loading||!usable()||Boolean(notesError)):''}${status.state!=='idle'?button(`data-message-check="${e(item.id)}"`,'核查已读状态',busy||loading||!usable()):''}</div>${status.message?`<p class="${status.state==='error'||status.state==='uncertain'?'pt-error':'quiet-note'}" role="${status.state==='error'||status.state==='uncertain'?'alert':'status'}">${e(status.message)}</p>`:''}</article>`;
  }).join('')||'<p class="quiet-note">'+(unreadOnly?'本次读取的通知中没有未读消息。':'当前服务未返回通知；这不代表所有来源均没有新消息。')+'</p>':''}</div><h2 class="message-reminders-heading">已设置的提醒</h2><p class="quiet-note">这里显示服务端保存的记录。可逐项进入设置并明确确认操作；保存不等于发送，已提交不等于邮件送达或已读。</p>${reminderError?`<p class="pt-error" role="alert">提醒读取失败：${e(reminderError)}${reminders?'。以下为上次快照。':''}</p>`:''}<div class="reminder-list">${reminders?reminders.map(item=>`<article class="reminder-row" data-reminder-id="${e(item.id)}"><div class="section-top"><h3>${e(reminderChannel(item.channel))}</h3><span class="tag">${loading||reminderError||pageError?'上次：':''}${e(reminderStatus(item.status))}</span></div><p>${e(time(item.due_at))}</p><p class="quiet-note">${e(deliveryLabel(item))} · 事项版本 ${item.item_revision}</p>${item.last_error?'<p class="quiet-note">上次处理未成功，请核查服务状态。</p>':''}${button(`data-message-open="${e(item.item_id)}"`,'查看关联事项 ↗')}${openReminders?button(`data-reminder-manage="${e(item.item_id)}"`,'管理此事项提醒',loading||!usable()||Boolean(reminderError)):''}</article>`).join('')||'<p class="quiet-note">本次未读取到提醒记录。</p>':''}</div></section></div></section>`;
  if(focusKey)main.querySelector(focusKey)?.focus({preventScroll:true});
 }
 async function load(){
  if(loading||!active||disposed)return;
  const token=++generation,startEpoch=epoch;controller=new AbortController();loading=true;pageError='';paint();
  try{
   const [cap,status]=await Promise.all([api.capabilitySnapshot(controller.signal),api.syncStatus(controller.signal)]);
   if(disposed||token!==generation)return;
   caps=cap;snapshot=status;
   if(status.mode!==cap.data_mode)throw new Error('消息与服务的数据模式不一致，暂不能确认当前消息。');
   if(cap.data_mode==='fixture'&&!status.demo_reference_at)throw new Error('合成服务未提供演示参照时间，暂不能核实消息模式。');
   checked=true;
   if(!usable()){notifications=null;reminders=null;notesError='';reminderError='';return;}
   const results=await Promise.allSettled([api.notifications(controller.signal),api.reminders(undefined,controller.signal)]);
   if(disposed||token!==generation)return;
   const [notes,rem]=results;notesError=resultError(notes);reminderError=resultError(rem);
   if(notes.status==='fulfilled')notifications={...notes.value,items:notes.value.items.map(item=>{
    const receipt=receipts.get(item.id);return receipt?.epoch>startEpoch?{...item,read_at:receipt.read_at}:item;
   })};
   if(rem.status==='fulfilled')reminders=rem.value;
  }catch(cause){if(disposed||token!==generation)return;pageError=cause.name==='AbortError'?'消息读取已停止，请刷新。':cause.message;checked=true;}
  finally{if(!disposed&&token===generation){loading=false;paint();}}
 }
 function applyRead(item){
  receipts.set(item.id,{epoch:++epoch,read_at:item.read_at});
  if(notifications)notifications.items=notifications.items.map(current=>current.id===item.id?{...current,read_at:item.read_at}:current);
  phases.set(item.id,{state:'idle',message:''});
 }
 async function checkRead(id){
  try{
   const value=await api.notifications();if(disposed)return;
   const item=value.items.find(item=>item.id===id);
   if(item?.read_at){applyRead(item);return true;}
   phases.set(id,{state:'uncertain',message:item?'服务返回仍为未读；结果尚未确认，请稍后核查。':'本次未找到该消息，无法确认已读结果。'});
  }catch{if(!disposed)phases.set(id,{state:'uncertain',message:'暂时无法确认已读结果。请先核查，不要重复提交。'});}
  return false;
 }
 async function mark(id){
  const item=notifications?.items.find(item=>item.id===id),status=phase(id);
  if(!item||item.read_at||!usable()||loading||notesError||['saving','checking','uncertain'].includes(status.state))return;
  phases.set(id,{state:'saving',message:'正在保存已读状态…'});paint();
  try{const value=await api.markNotificationRead(id);if(disposed)return;applyRead(value);}
  catch(cause){
   if(disposed)return;
   if(cause.status>=400&&cause.status<500)phases.set(id,{state:'error',message:'未能标为已读：'+cause.message});
   else{phases.set(id,{state:'checking',message:'保存结果未确认，正在仅用读取核查…'});paint();await checkRead(id);}
  }
  paint(unreadOnly?'[data-messages-unread]':`[data-message-open]`);
 }
 main.addEventListener('click',event=>{
  if(!active)return;const target=event.target.closest('button');if(!target)return;
  if(target.hasAttribute('data-messages-refresh'))void load();
  else if(target.hasAttribute('data-message-open'))openItem(target.dataset.messageOpen);
  else if(target.hasAttribute('data-reminder-manage'))void openReminders?.(target.dataset.reminderManage);
  else if(target.hasAttribute('data-message-read'))void mark(target.dataset.messageRead);
  else if(target.hasAttribute('data-message-check')){
   const id=target.dataset.messageCheck;if(['saving','checking'].includes(phase(id).state)||loading||!usable())return;
   phases.set(id,{state:'checking',message:'正在读取已读状态…'});paint();void checkRead(id).then(()=>paint('[data-messages-unread]'));
  }
 },{signal:life.signal});
 main.addEventListener('change',event=>{if(active&&event.target.hasAttribute('data-messages-unread')){unreadOnly=event.target.checked;paint('[data-messages-unread]');}},{signal:life.signal});
 return {render(){if(!active){active=true;paint();void load();}else paint();},refresh(){if(!active||disposed)return;generation++;controller?.abort();loading=false;void load();},leave(){active=false;generation++;controller?.abort();loading=false;},dispose(){disposed=true;active=false;generation++;controller?.abort();life.abort();}};
}
