import {browserPushSupport,currentPushSubscription,subscribeBrowser} from '../web-push';
import {settingsMenu} from './connection-settings.js';

const storageKey='baymuse-web-push-device';
const date=new Intl.DateTimeFormat('zh-CN',{dateStyle:'medium',timeZone:'Asia/Shanghai'});

export function createPushSettings({api,main,e,heading}){
 const lifetime=new AbortController();
 let active=false,controller=null,busy=false,serverReady=false,devices=null,subscription=null;
 let localId='',pendingRemoval=null,message='',warning=false,fixture=false;
 try{localId=localStorage.getItem(storageKey)||'';}catch{}
 function remember(id){
  localId=id;
  try{if(id)localStorage.setItem(storageKey,id);else localStorage.removeItem(storageKey);}catch{}
 }
 function paint(){
 if(!active)return;
  const supported=browserPushSupport();
  const permission=supported?Notification.permission:'denied';
  const linked=Boolean(subscription&&devices?.some(device=>device.id===localId&&device.status==='active'));
  let status='可以启用浏览器推送。';
  if(!supported)status='浏览器推送需要支持通知的浏览器和 HTTPS。';
  else if(permission==='denied')status='通知权限已关闭，可在浏览器的网站设置中修改。';
  else if(linked)status='此浏览器已订阅。';
  else if(subscription)status='此浏览器已有订阅，可重新关联到本应用。';
  else if(!serverReady)status='当前服务尚未开放浏览器推送。';
  const actions=`<div class="message-actions">
   <button class="secondary" type="button" data-push-action="enable" ${busy||!serverReady||!supported||permission==='denied'||linked||!devices?'disabled':''}>${subscription?'关联此浏览器':'启用此浏览器'}</button>
   ${subscription&&!linked?`<button class="text-link" type="button" data-push-action="local" ${busy?'disabled':''}>撤销浏览器订阅</button>`:''}
  </div>`;
  const list=devices?.map((item,index)=>{
   const label=item.id===localId?'此浏览器':`订阅 ${index+1}`;
   return `<div class="setting-row"><div>${label}<p>${item.status==='active'?'有效':'已失效'} · 创建于 ${date.format(new Date(item.created_at))}${item.failure_count?` · 最近连续失败 ${item.failure_count} 次`:''}</p></div><button class="secondary" type="button" data-push-action="remove" data-device="${e(item.id)}" ${busy?'disabled':''}>撤销</button></div>`;
  }).join('');
  const confirmation=pendingRemoval?`<div class="review-note"><p>确认撤销该订阅？此设备将停止接收浏览器推送。</p><div class="message-actions"><button class="secondary" type="button" data-push-action="confirm" ${busy?'disabled':''}>确认撤销</button><button class="text-link" type="button" data-push-action="back" ${busy?'disabled':''}>返回</button></div></div>`:'';
  main.innerHTML=`<section class="page connection-settings">${heading('设置')}<div class="settings-grid">${settingsMenu('push')}<section class="settings-section" aria-label="浏览器推送">
   <div class="section-top"><h2>浏览器推送</h2><button class="secondary" type="button" data-push-action="refresh" ${busy||controller?'disabled':''}>刷新状态</button></div>
   <p class="quiet-note">${controller?'正在核查订阅…':status}${fixture?' 当前为合成演示模式。':''}</p>
   ${actions}
   <p class="quiet-note">推送会发给所有有效订阅。点击通知可打开事项，消息中心的已读状态由你操作。</p>
   <h3 class="connection-subheading">设备订阅</h3>
   ${list||(devices?'<p class="quiet-note">当前没有设备订阅。</p>':'')}
   ${confirmation}
   ${message?`<p class="${warning?'connection-error':'quiet-note'}" role="${warning?'alert':'status'}">${e(message)}</p>`:''}
  </section></div></section>`;
 }
 async function refresh(){
  if(!active||controller||busy)return;
  const request=new AbortController();
  controller=request;paint();
  const signal=AbortSignal.any([request.signal,AbortSignal.timeout(10000)]);
  const results=await Promise.allSettled([api.capabilitySnapshot(signal),api.pushDevices(signal),currentPushSubscription()]);
  if(request.signal.aborted)return;
  controller=null;
  const [cap,list,local]=results;
  serverReady=cap.status==='fulfilled'&&cap.value.features.web_push==='ready';
  fixture=cap.status==='fulfilled'&&cap.value.data_mode==='fixture';
  devices=list.status==='fulfilled'?list.value:null;
  subscription=local.status==='fulfilled'?local.value:null;
  if(cap.status==='rejected'||list.status==='rejected'||local.status==='rejected'){
   message='部分推送状态暂时无法核实，可刷新再试。';warning=true;
  }
  paint();
 }
 async function change(action){
  if(busy||controller||!active)return;
  busy=true;message='';warning=false;paint();
  try{
   if(action==='enable'){
    const permission=Notification.permission==='granted'?'granted':await Notification.requestPermission();
    if(permission!=='granted')throw new Error('浏览器尚未授权通知');
    subscription=await subscribeBrowser(await api.webPushKey());
    const device=await api.savePushDevice(subscription);
    if(device.status!=='active')throw new Error('服务未确认订阅有效');
    remember(device.id);
    message='已保存此浏览器的推送订阅。';
   }else{
    const id=pendingRemoval;
    if(id!=='local')await api.removePushDevice(id);
    if(id===localId||id==='local'){
     if(id===localId)remember('');
     const current=await currentPushSubscription();
     if(current&&!(await current.unsubscribe())&&await currentPushSubscription())throw new Error('浏览器未确认取消订阅');
    }
    pendingRemoval=null;
    message='已撤销所选订阅。';
   }
  }catch(error){
   warning=true;
   message=action==='enable'?'启用未完成。请核查授权和服务配置后重试。':'撤销结果待核查。请刷新状态后重试。';
   if(error instanceof DOMException&&error.name==='NotAllowedError')message='浏览器尚未授权通知。';
  }finally{
   busy=false;
   void refresh();
  }
 }
 main.addEventListener('click',event=>{
  const button=event.target.closest('[data-push-action]');
  if(!active||!button||button.disabled||busy)return;
  const action=button.dataset.pushAction;
  if(action==='enable')void change(action);
  else if(action==='confirm'&&pendingRemoval)void change(action);
  else if(action==='refresh'){message='';warning=false;void refresh();}
  else if(action==='back'){pendingRemoval=null;paint();}
  else if(action==='local'||action==='remove'){pendingRemoval=action==='local'?'local':button.dataset.device;paint();}
 },{signal:lifetime.signal});
 function leave(){active=false;controller?.abort();controller=null;pendingRemoval=null;}
 return {render(){if(active)return;active=true;paint();void refresh();},leave,dispose(){leave();lifetime.abort();}};
}
