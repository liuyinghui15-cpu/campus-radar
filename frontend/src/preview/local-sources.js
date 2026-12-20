import {settingsMenu} from './connection-settings.js';

async function request(path,method='GET',body,signal){
 const response=await fetch('/api/'+path,{method,signal:signal?AbortSignal.any([signal,AbortSignal.timeout(15000)]):AbortSignal.timeout(15000),headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 const value=await response.json();
 if(response.status===401)window.dispatchEvent(new Event('baymuse-login-required'));
 if(!response.ok)throw new Error(value.error?.message||value.detail?.error?.message||'请求失败，请重新核查');
 return value;
}

const labels={wechat:'微信',wecom:'企业微信'};
function validTimestamp(value){
 return typeof value==='string'&&(/[+-]\d{2}:\d{2}$|Z$/.test(value))&&Number.isFinite(Date.parse(value));
}
function validSnapshot(value,type){
 if(!value||value.mode!=='real'||value.connection_id!==type+'-file')return false;
 if(!['idle','running','succeeded','failed'].includes(value.status))return false;
 if(!Number.isInteger(value.sources_seen)||value.sources_seen<0)return false;
 if(!Number.isInteger(value.items_written)||value.items_written<0)return false;
 if(value.last_success_at!==null&&!validTimestamp(value.last_success_at))return false;
 const hasJobId=typeof value.job_id==='string'&&value.job_id.length>0;
 if(value.status==='idle'&&value.job_id!==null)return false;
 if(value.status!=='idle'&&!hasJobId)return false;
 if(value.status==='failed'&&(!value.error||typeof value.error.code!=='string'||typeof value.error.message!=='string'))return false;
 if(value.status!=='failed'&&value.error!==null)return false;
 if(value.schedule!=null){
  const s=value.schedule;
  if(typeof s.automatic!=='boolean')return false;
  if(!Number.isInteger(s.interval_seconds)||s.interval_seconds<60||s.interval_seconds>86400)return false;
  if(!Number.isInteger(s.revision)||s.revision<1)return false;
  if(s.next_check_at!==null&&!validTimestamp(s.next_check_at))return false;
 }
 return true;
}
function catalogSummary(value,type){
 const fields=['groups','messages_seen','messages_in_window','messages_outside_window','messages_without_time','messages_duplicate'];
 if(value?.source_type!==type||value.data_mode!=='real'||fields.some(key=>!Number.isInteger(value[key])||value[key]<0)||
    value.messages_without_time>value.messages_in_window||
    value.messages_in_window+value.messages_outside_window+value.messages_duplicate!==value.messages_seen)throw new Error('群目录读取范围响应无效');
 return `已读取 ${value.groups} 个群，文件共 ${value.messages_seen} 条，回看范围内可导入 ${value.messages_in_window} 条，范围外 ${value.messages_outside_window} 条，重复 ${value.messages_duplicate} 条。范围内 ${value.messages_without_time} 条缺少发送时间，需核对原消息。可先进入「选择群聊」保存范围，再同步或开启自动检查。`;
}
function validRecord(value){
 if(!value||!Object.hasOwn(labels,value.source_type)||value.connection_id!==value.source_type+'-file'||
    typeof value.configured!=='boolean'||typeof value.automatic!=='boolean'||
    !Number.isInteger(value.revision)||value.revision<0||
    !Number.isInteger(value.interval_seconds)||value.interval_seconds<60||value.interval_seconds>86400||
    !value.config||typeof value.config!=='object'||Array.isArray(value.config))return false;
 if(!value.configured)return Object.keys(value.config).length===0;
 return typeof value.config.import_path==='string'&&typeof value.config.account_alias==='string'&&
  Number.isInteger(value.config.lookback_hours)&&value.config.lookback_hours>=1&&value.config.lookback_hours<=720;
}
export function createLocalSources({main,e,heading}){
 const life=new AbortController();
 let active=false,controller=null,timer=0,busy=false;
 const records=new Map(),snapshots=new Map();
 const checking=new Map();
 function feedback(type,text,error=false){
  const node=main.querySelector(`[data-local-feedback="${type}"]`);
  if(node){node.textContent=text;node.className=error?'pt-error':'quiet-note';}
 }
 function formHTML(value){
  const type=value.source_type,config=value.config,snapshot=snapshots.get(type);
  return `<form class="account-section personal-time-form local-source-form" data-local-source="${type}"><h2>${labels[type]}导出来源</h2><div class="account-field-grid"><label class="pt-field">本机 JSON 导出文件或文件夹绝对路径<input name="import_path" required value="${e(config.import_path||'')}" placeholder="例如 C:\\Users\\你的用户名\\Documents\\group-messages.json 或文件夹 exports" /></label><label class="pt-field">账号别名<input name="account_alias" required maxlength="80" value="${e(config.account_alias||'')}" /></label><label class="pt-field">回看小时数<input name="lookback_hours" type="number" min="1" max="720" required value="${config.lookback_hours||72}" /></label><label class="pt-field">自动检查间隔秒数<input name="interval_seconds" type="number" min="60" max="86400" required value="${value.interval_seconds}" /></label></div><label class="local-source-choice"><input name="automatic" type="checkbox" ${value.automatic?'checked':''} /> 定时检查导出文件更新</label><label class="local-source-choice"><input name="consent" type="checkbox" required /> 我已获授权处理该账号群消息，并同意所选群正文发送给已配置的模型服务</label><p class="quiet-note">只读取用户提供的规范化 JSON 文件或文件夹中的 JSON 文件。可先读取群目录并在「选择群聊」保存授权范围。首次未保存群范围时，同步包含文件中的全部群聊。文件夹会按文件名顺序发现新增 .json 文件，重复 external_id 和内容哈希不会产生重复来源或事项。最多 500 个文件、100 MB 总大小、20000 条消息。账号别名用于隔离来源，同一账号继续使用原别名，切换账号时请填写不同别名。</p><p class="quiet-note" data-local-status="${type}">${e(statusText(snapshot,value))}</p><p role="status" data-local-feedback="${type}"></p><div class="account-actions"><button class="primary" type="submit">保存${labels[type]}配置</button><button class="secondary" type="button" data-local-catalog="${type}" ${value.configured?'':'disabled'}>读取群目录</button><button class="secondary" type="button" data-local-sync="${type}" ${value.configured?'':'disabled'}>同步一次</button><button class="secondary" type="button" data-local-stop="${type}" ${value.configured?'':'disabled'}>暂停自动同步并停止当前任务</button><button class="text-link" type="button" data-local-refresh="${type}">核查状态</button></div></form>`;
 }
 function statusText(snapshot,value){
  const schedule=snapshot?.schedule||value;
  const automatic=schedule.automatic?`自动检查已开启，间隔 ${schedule.interval_seconds} 秒。`:'自动检查已暂停。';
  if(!snapshot)return automatic+' 正在核查任务…';
  const state={idle:'尚未同步',running:'同步运行中',succeeded:'最近同步已完成',failed:'最近同步未完成'}[snapshot.status]||'任务状态待核查';
  const success=snapshot.last_success_at?Date.parse(snapshot.last_success_at):NaN;
  const last=Number.isFinite(success)?` 最近成功时间 ${new Date(success).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}（北京时间）。`:'';
  const next=snapshot.schedule?.next_check_at;
  const retry=next?` 最早检查时间 ${new Date(next).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}（北京时间），等待服务调度与其他来源任务结束。`:'';
  const help={LOCAL_SOURCE_READ_FAILED:'请核对文件路径、格式与权限，修好后可同步一次。',PARTIAL_EXTRACTION_FAILED:'请核对模型配置和网络后重试，已完成结果保留。',SYNC_INTERRUPTED:'服务已恢复，可同步一次继续处理。',SYNC_CANCELLED:'任务已停止，可同步一次或重新保存自动检查配置。'}[snapshot.error?.code]||'';
  const error=snapshot.error?.message?` ${snapshot.error.message}。`:'';
  const guidance=help?` ${help}`:'';
  return `${automatic} ${state}，读取 ${snapshot.sources_seen} 条来源，写入 ${snapshot.items_written} 项。${last}${error}${guidance}${retry}`;
 }
 async function refresh(type){
  if(!active||controller.signal.aborted||checking.get(type)===controller.signal)return;
  checking.set(type,controller.signal);
  const signal=controller.signal;
  try{
   const snapshot=await request('sync/status?'+new URLSearchParams({connection_id:type+'-file'}),'GET',undefined,signal);
   if(!active||signal.aborted)return;
   if(!validSnapshot(snapshot,type)||snapshot.schedule&&snapshot.schedule.revision<records.get(type).revision)throw new Error('任务状态响应无效，请重新核查');
   snapshots.set(type,snapshot);
   const node=main.querySelector(`[data-local-status="${type}"]`);
   if(node)node.textContent=statusText(snapshot,records.get(type));
  }catch(error){if(active&&!signal.aborted){
   snapshots.delete(type);
   const node=main.querySelector(`[data-local-status="${type}"]`);
   if(node)node.textContent='当前状态未核实，请核查状态后操作。';
   feedback(type,'状态核查失败：'+error.message,true);
  }}
  finally{if(checking.get(type)===signal)checking.delete(type);}
 }
 async function poll(signal=controller.signal){
  if(!active||signal.aborted)return;
  await Promise.all([...records.keys()].map(refresh));
  if(active&&!signal.aborted)timer=setTimeout(()=>poll(signal),3000);
 }
 async function render(){
  leave();active=true;controller=new AbortController();const signal=controller.signal;
  snapshots.clear();
  main.innerHTML=`<section class="page account-settings">${heading('群聊文件同步')}<div class="settings-grid">${settingsMenu('imports')}<div class="settings-section"><p role="status">正在读取本机来源配置…</p></div></div></section>`;
  try{
   const result=await request('local-sources','GET',undefined,signal);
   if(!active||signal.aborted)return;
   if(result.data_mode!=='real'||!Array.isArray(result.items)||result.items.length!==2||!result.items.every(validRecord)||new Set(result.items.map(value=>value.source_type)).size!==2)throw new Error('本机来源配置响应格式无效');
   records.clear();for(const value of result.items)records.set(value.source_type,value);
   main.querySelector('.settings-section').innerHTML=`<p class="quiet-note">本页定时读取你提供的导出文件，文件更新后导入并提取。覆盖范围由导出内容决定；电脑休眠或服务停止期间暂停。</p>${result.items.map(formHTML).join('')}<a class="text-link" href="#settings/groups">选择要提取的群聊 ↗</a><details class="local-export-example"><summary>查看导出 JSON 格式</summary><pre>${e(JSON.stringify({messages:[{container_id:'group@chatroom',external_id:'stable-message-1',channel_label:'通知群',body_text:'讲座将于明天下午举行。',sent_at:'2026-12-17T10:00:00+08:00',links:[]}]},null,2))}</pre><p class="quiet-note">微信 container_id 使用 @chatroom 群标识，企业微信使用 R: 群标识。external_id 在重复导出时保持稳定，sent_at 填原始发送时间。导出者须在图片 OCR 文字中保留「本机识别，需人工核对」标记，或在 coverage_note 中标记「本机 OCR 识别」。系统按标记提示人工复核，导出文字与标记准确性由使用者核对。</p></details>`;
   await poll();
  }catch(error){if(active&&!signal.aborted)main.querySelector('.settings-section').innerHTML=`<p role="alert" class="pt-error">${e(error.message)}</p><button class="secondary" data-local-reload>重新读取</button>`;}
 }
 function lock(value){
  busy=value;
  main.querySelectorAll('.local-source-form').forEach(form=>{
   form.querySelectorAll('button,input').forEach(node=>node.disabled=value);
   if(!value&&!records.get(form.dataset.localSource)?.configured)form.querySelectorAll('[data-local-sync],[data-local-stop],[data-local-catalog]').forEach(button=>button.disabled=true);
  });
 }
 main.addEventListener('submit',async event=>{
  const form=event.target;if(!active||!form.matches('[data-local-source]'))return;
  event.preventDefault();if(busy)return;
  const type=form.dataset.localSource,old=records.get(type),data=new FormData(form),signal=controller.signal;
  const payload={config:{import_path:String(data.get('import_path')).trim(),account_alias:String(data.get('account_alias')).trim(),lookback_hours:Number(data.get('lookback_hours'))},automatic:data.has('automatic'),interval_seconds:Number(data.get('interval_seconds')),consent:data.has('consent'),revision:old.revision};
  lock(true);
  try{
   await request('local-sources/'+type,'PUT',payload,signal);
   if(!active||signal.aborted)return;
   // Reread after a write, including an uncertain response, before another save.
   await render();feedback(type,'配置已保存。可先读取群目录并保存所选群范围，再同步消息。');
  }catch(error){if(active&&!signal.aborted){await render();feedback(type,'保存结果需核查：'+error.message+'；已重新读取配置，请确认当前状态后操作。',true);}}
  finally{if(active&&!signal.aborted)lock(false);}
 },{signal:life.signal});
 main.addEventListener('click',async event=>{
  const button=event.target.closest('button');if(!active||!button||busy)return;
  if(button.hasAttribute('data-local-reload')){void render();return;}
  const type=button.dataset.localSync||button.dataset.localStop||button.dataset.localRefresh||button.dataset.localCatalog;
  if(!type)return;
  if(button.hasAttribute('data-local-refresh')){void refresh(type);return;}
  const signal=controller.signal;lock(true);
  try{
   if(button.hasAttribute('data-local-catalog')){
    const result=await request('local-sources/'+type+'/catalog','POST',{},signal);
    const summary=catalogSummary(result,type);
    if(active&&!signal.aborted)feedback(type,summary);
   }else if(button.hasAttribute('data-local-stop')){
    await request('local-sources/'+type+'/stop','POST',{job_id:snapshots.get(type)?.job_id||null},signal);
    if(!active||signal.aborted)return;await render();feedback(type,'自动检查已暂停。当前任务将在文件读取或单条提取结束后停止，已完成结果保留。');
   }else{
    const reply=await request('sync','POST',{connection_id:type+'-file'},signal);
    if(reply.status!=='running'||typeof reply.job_id!=='string'||typeof reply.connection_id!=='string')throw new Error('同步响应任务标识无效');
    if(active&&!signal.aborted){feedback(type,reply.connection_id===type+'-file'?'同步请求已提交，正在核查任务状态。':'已有其他来源同步运行，本次未启动新任务。');await refresh(type);}
   }
  }catch(error){if(active&&!signal.aborted){feedback(type,'请求结果需核查：'+error.message+'。请核查状态后再操作。',true);await refresh(type);}}
  finally{if(active&&!signal.aborted)lock(false);}
 },{signal:life.signal});
 function leave(){active=false;clearTimeout(timer);controller?.abort();busy=false;}
 return {render,leave,dispose(){leave();life.abort();}};
}
