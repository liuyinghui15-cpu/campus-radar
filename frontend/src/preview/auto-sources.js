import {settingsMenu} from './connection-settings.js';

const labels={wechat:'微信',wecom:'企业微信'};
const readinessLabels={
 not_configured:'尚未配置',not_implemented:'当前模式尚未开放',adapter_unavailable:'本机自动读取器尚未接入',
 needs_admin:'需要管理员辅助进程',client_unavailable:'本机客户端不可用',
 key_unavailable:'本机数据库密钥不可用',key_scan_denied:'密钥读取权限不足',paused:'自动计划已暂停',
 syncing:'同步进行中',connected:'最近同步成功',error:'最近同步失败',recovering:'上次运行已中断，等待恢复',
};
const errorHints={
 AUTO_SOURCE_ADAPTER_UNAVAILABLE:'本机自动读取器尚未接入，系统没有读取客户端数据。',
 CLIENT_NOT_RUNNING:'请打开对应客户端后重新核查。',
 ACCOUNT_MISMATCH:'账号校验未通过，请核对本机账号配置。',
 KEY_UNAVAILABLE:'未取得读取密钥，请在获授权的管理员环境核查。',
 KEY_SCAN_DENIED:'密钥读取权限不足，请使用获授权的管理员环境。',
 SOURCE_DB_UNREADABLE:'本机来源数据库暂不可读，可恢复后重试。',
 V2_KEY_UNAVAILABLE:'图片密钥不可用，WeChat 4.1 V2 图片仍无法识别。',
 EXTRACTION_UNAVAILABLE:'提取服务不可用，来源保留，可在服务恢复后重试。',
 PARTIAL_EXTRACTION_FAILED:'部分来源提取失败，已完成结果保留。',
 SYNC_CANCELLED:'任务已停止，已完成结果保留。',
 SYNC_INTERRUPTED:'服务重启时任务中断，来源保留，可重新同步。',
};
const knownReadiness=new Set(Object.keys(readinessLabels));
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const timestamp=value=>typeof value==='string'&&(/[+-]\d{2}:\d{2}$|Z$/.test(value))&&Number.isFinite(Date.parse(value));
const strings=value=>Array.isArray(value)&&value.every(item=>typeof item==='string'&&item.trim()===item&&!/[\0\r\n]/.test(item));
const nonempty=value=>typeof value==='string'&&value.trim()===value&&value.length>0;

async function request(path,method='GET',body,signal){
 const response=await fetch('/api/'+path,{
  method,signal:signal?AbortSignal.any([signal,AbortSignal.timeout(15000)]):AbortSignal.timeout(15000),
  headers:{Accept:'application/json','Content-Type':'application/json'},
  body:body===undefined?undefined:JSON.stringify(body),
 });
 const value=await response.json().catch(()=>null);
 if(response.status===401)window.dispatchEvent(new Event('baymuse-login-required'));
 if(!response.ok)throw Object.assign(new Error(value?.error?.message||value?.detail?.error?.message||`请求失败（${response.status}）`),{status:response.status,code:value?.error?.code});
 if(value===null)throw new Error('服务未返回有效 JSON');
 return value;
}

function validConfig(type,config,configured){
 if(!object(config))return false;
 if(!configured)return Object.keys(config).length===0;
 if(type==='wechat')return Object.keys(config).length===5&&
  nonempty(config.wechat_dir)&&nonempty(config.self_wxid)&&
  Number.isInteger(config.lookback_hours)&&config.lookback_hours>=1&&config.lookback_hours<=720&&
  strings(config.poster_ocr_conversations)&&nonempty(config.node);
 return Object.keys(config).length===8&&nonempty(config.account_dir)&&
  nonempty(config.expected_self_id)&&nonempty(config.expected_corp_id)&&
  nonempty(config.expected_corp_name)&&config.groups_only===true&&
  strings(config.allowed_conversations)&&Number.isInteger(config.lookback_hours)&&
  config.lookback_hours>=1&&config.lookback_hours<=720&&strings(config.poster_ocr_conversations);
}

function validConnection(value,type){
 if(!object(value)||value.source_type!==type||value.connection_id!==type+'-auto'||value.mode!=='auto'||
  typeof value.configured!=='boolean'||value.supported!==true||!knownReadiness.has(value.readiness)||
  typeof value.automatic!=='boolean'||!Number.isInteger(value.interval_seconds)||value.interval_seconds<60||value.interval_seconds>86400||
  !Number.isInteger(value.revision)||value.revision<0||!validConfig(type,value.config,value.configured)||
  !object(value.access)||value.access.client!==(type==='wechat'?'weixin':'wxwork')||
  value.access.key_scan!=='admin_helper_only'||typeof value.access.requires_admin!=='boolean'||typeof value.access.adapter_available!=='boolean'||
  !object(value.group_scope)||!Number.isInteger(value.group_scope.total)||value.group_scope.total<0||
  !Number.isInteger(value.group_scope.selected)||value.group_scope.selected<0||value.group_scope.selected>value.group_scope.total||
  typeof value.group_scope.saved!=='boolean'||
  (value.last_success_at!==null&&!timestamp(value.last_success_at)))return false;
 if(value.schedule!==null&&value.schedule!==undefined){
  const schedule=value.schedule;
  if(typeof schedule.automatic!=='boolean'||!Number.isInteger(schedule.interval_seconds)||
   schedule.interval_seconds<60||schedule.interval_seconds>86400||!Number.isInteger(schedule.revision)||
   schedule.revision<1||(schedule.next_check_at!==null&&!timestamp(schedule.next_check_at)))return false;
 }
 if(value.run!==null&&value.run!==undefined){
  const run=value.run;
  if(!object(run)||!['running','succeeded','failed'].includes(run.status)||typeof run.job_id!=='string'||!run.job_id||
   !Number.isInteger(run.sources_seen)||run.sources_seen<0||!Number.isInteger(run.items_written)||run.items_written<0||
   (run.error_code!==null&&typeof run.error_code!=='string'))return false;
 }
 return true;
}

function validateList(value){
 if(!object(value)||value.data_mode!=='real'||!Array.isArray(value.items)||value.items.length!==2||
  !value.items.every(item=>object(item)&&validConnection(item,item.source_type))||
  new Set(value.items.map(item=>item.source_type)).size!==2||
  !['wechat','wecom'].every(type=>value.items.some(item=>item.source_type===type)))throw new Error('本机自动来源状态响应格式无效');
 return value.items;
}

function validateSyncStatus(value,type){
 if(!object(value)||value.connection_id!==type+'-auto'||value.mode!=='real'||
  !['idle','running','succeeded','failed'].includes(value.status)||
  !(value.job_id===null||typeof value.job_id==='string'&&value.job_id.length>0)||
  !Number.isInteger(value.pending_count)||value.pending_count<0||
  !Number.isInteger(value.sources_seen)||value.sources_seen<0||
  !Number.isInteger(value.items_written)||value.items_written<0||
  !(value.last_success_at===null||timestamp(value.last_success_at))||
  !(value.error===null||object(value.error)&&typeof value.error.code==='string'&&typeof value.error.message==='string')){
  throw new Error('本机同步状态响应格式无效');
 }
 if(value.status==='idle'&&value.job_id!==null||value.status!=='idle'&&value.job_id===null)throw new Error('本机同步任务标识与状态不一致');
 return value;
}

function listInput(value){return value.split(/[\r\n,]+/).map(item=>item.trim()).filter(Boolean);}
function joinedInput(value){return Array.isArray(value)?value.join(', '):'';}
function time(value){return value?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'medium',timeStyle:'short'}).format(new Date(value))+'（北京时间）':'尚无成功读取记录';}

export function createAutoSources({main,e,heading}){
 const lifetime=new AbortController();
 let active=false,controller=null,timer=0,busy=false,stale=false,message='',warning=false;
 const records=new Map(),syncSnapshots=new Map();
 function note(text,isError=false){message=text;warning=isError;paint();}
 function stateText(record){
  if(!record.configured)return readinessLabels.not_configured;
  if(record.run?.error_code==='SYNC_INTERRUPTED')return readinessLabels.recovering;
  if(record.run?.error_code==='SYNC_CANCELLED')return '同步已停止，自动计划已暂停';
  if(record.run?.status==='running')return readinessLabels.syncing;
  if(record.readiness==='paused')return '自动计划已暂停';
  return readinessLabels[record.readiness]||'状态待核查';
 }
 function accessNote(record){
  if(record.access.requires_admin)return '本机读取需要获授权的管理员 PowerShell/辅助进程。应用不会自行提权，也不会保存客户端密钥。';
  return '仅读取本机客户端和已授权群聊，不通过网络抓取消息。';
 }
 function form(record){
  const type=record.source_type,config=record.config;
  const canUseReader=record.access.adapter_available&&
   !['not_configured','not_implemented','adapter_unavailable','needs_admin','syncing'].includes(record.readiness);
  const disabled=busy||stale||Boolean(record.run?.status==='running');
  const list=value=>e(joinedInput(value));
  const fields=type==='wechat'?`
   <label class="pt-field">微信数据目录<input name="wechat_dir" required maxlength="2000" value="${e(config.wechat_dir||'')}" placeholder="本机微信 db_storage 目录" /></label>
   <label class="pt-field">当前账号标识<input name="self_wxid" required maxlength="200" value="${e(config.self_wxid||'')}" /></label>
   <label class="pt-field">Node.js 命令<input name="node" required maxlength="500" value="${e(config.node||'node')}" /></label>
   <label class="pt-field">本机 OCR 群范围<input name="poster_ocr_conversations" value="${list(config.poster_ocr_conversations)}" placeholder="留空关闭；或输入授权群 ID / *" /></label>`:`
   <label class="pt-field">企业微信数据目录<input name="account_dir" required maxlength="2000" value="${e(config.account_dir||'')}" placeholder="本机企业微信账号目录" /></label>
   <label class="pt-field">当前账号标识<input name="expected_self_id" required maxlength="200" value="${e(config.expected_self_id||'')}" /></label>
   <label class="pt-field">企业标识<input name="expected_corp_id" required maxlength="200" value="${e(config.expected_corp_id||'')}" /></label>
   <label class="pt-field">企业名称<input name="expected_corp_name" required maxlength="200" value="${e(config.expected_corp_name||'')}" /></label>
   <label class="pt-field">授权 R: 群范围<input name="allowed_conversations" required value="${list(config.allowed_conversations||['*'])}" placeholder="填写获授权的 R: 群 ID，全部授权群可填 *" /></label>
   <label class="pt-field">本机 OCR 群范围<input name="poster_ocr_conversations" value="${list(config.poster_ocr_conversations)}" placeholder="留空关闭；或输入授权 R: 群 ID / *" /></label>
   <input type="hidden" name="groups_only" value="true" />`;
  const run=record.run;
  const runInfo=run?`最近运行：${e(stateText(record))} · 来源 ${run.sources_seen} 条 · 写入 ${run.items_written} 项${run.error_code?` · ${e(run.error_code)}`:''}`:'尚无同步运行记录。';
  const scope=record.group_scope;
  const scheduleInfo=record.automatic?`自动计划已开启，间隔 ${record.interval_seconds} 秒。`:'自动计划已关闭。';
  const next=record.schedule?.next_check_at?`下次计划检查 ${e(time(record.schedule.next_check_at))}。`:'';
  const success=`最近成功读取：${e(time(record.last_success_at))}。`;
  const canRead=record.configured&&record.supported&&canUseReader&&!stale&&!disabled;
  const canPause=record.configured&&(record.automatic||run?.status==='running')&&!stale&&!busy;
  const scheduleControl=canUseReader?`<label class="local-source-choice"><input name="automatic" type="checkbox" ${record.automatic?'checked':''} ${disabled?'disabled':''} /> 开启自动同步</label>`:
   `<p class="quiet-note">自动同步将在本机客户端、管理员读取条件和读取器均可用后开放。</p>`;
  return `<form class="account-section personal-time-form auto-source-form" data-auto-source="${type}">
   <h2>${labels[type]}本机自动读取</h2>
   <p class="auto-source-state" role="status">${e(stateText(record))}</p>
   <p class="quiet-note">${e(accessNote(record))}</p>
   <div class="account-field-grid">${fields}
    <label class="pt-field">回看小时数<input name="lookback_hours" type="number" min="1" max="720" required value="${config.lookback_hours||72}" /></label>
    <label class="pt-field">自动同步间隔秒数<input name="interval_seconds" type="number" min="60" max="86400" required value="${record.interval_seconds}" /></label>
   </div>
   ${scheduleControl}
   <label class="local-source-choice"><input name="consent" type="checkbox" required /> 我确认此账号及群聊属于获授权范围，并同意所选群正文发送给已配置的模型服务</label>
   <p class="quiet-note">首次目录读取只登记授权群；可到「选择群聊」保存范围后再同步。未保存群范围时，会使用已授权的全部群。新增群默认不纳入已保存范围。不会读取私聊、其他账号或 O: 应用。</p>
   <p class="quiet-note">${scheduleInfo}${success}${next}已选群 ${scope.selected}/${scope.total}${scope.saved?'（范围已保存）':'（尚未保存范围）'}。</p>
   <p class="quiet-note">${e(runInfo)}</p>
   ${record.readiness==='adapter_unavailable'?'<p class="quiet-note">B1/B2 本机读取适配器尚未接入。配置仅会保存，不会读取客户端或启动同步。</p>':''}
   ${record.readiness==='needs_admin'?'<p class="quiet-note">请在获授权的管理员 PowerShell 环境完成客户端读取辅助步骤，再刷新状态。</p>':''}
   ${type==='wechat'?'<p class="quiet-note">WeChat 4.1 V2 .dat 图片尚未支持，OCR 结果仍需人工核对。</p>':''}
   <div class="account-actions">
    <button class="primary" type="submit" ${disabled?'disabled':''}>保存本机读取配置</button>
    <button class="secondary" type="button" data-auto-catalog="${type}" ${canRead?'':'disabled'}>读取群目录</button>
    <button class="secondary" type="button" data-auto-sync="${type}" ${canRead?'':'disabled'}>同步一次</button>
    <button class="secondary" type="button" data-auto-stop="${type}" ${canPause?'':'disabled'}>暂停自动同步并停止当前任务</button>
    <button class="text-link" type="button" data-auto-refresh="${type}" ${busy?'disabled':''}>核查状态</button>
   </div>
  </form>`;
 }
 function paint(){
  if(!active)return;
  const forms=[...records.values()].map(form).join('');
  const pendingCount=[...syncSnapshots.values()][0]?.pending_count;
  main.innerHTML=`<section class="page connection-settings auto-sources">${heading('本机自动同步')}<div class="settings-grid">${settingsMenu('auto-sync')}<section class="settings-section" aria-label="本机自动同步">
   <div class="section-top"><h2>本机自动同步</h2><button class="secondary" data-auto-reload ${busy?'disabled':''}>${stale?'重新读取':'刷新状态'}</button></div>
   <p class="quiet-note">配置与状态仅属于当前本机账户。文件导入另在「群聊文件同步」。自动读取连接在真实端到端验收完成前不改变微信/企业微信能力状态。</p>
   ${stale?'<p class="connection-error" role="alert">当前状态待核查，不能据旧快照启动或修改同步。</p>':''}
   ${Number.isInteger(pendingCount)?`<p class="quiet-note">全来源待提取 ${pendingCount} 条。</p>`:''}
   ${forms||'<p class="quiet-note" role="status">正在读取本机自动来源状态…</p>'}
   <a class="text-link" href="#settings/groups">选择要处理的群聊 ↗</a>
   ${message?`<p class="${warning?'connection-error':'quiet-note'}" role="${warning?'alert':'status'}">${e(message)}</p>`:''}
  </section></div></section>`;
 }
 async function load(){
  if(!active||controller)return;
  clearTimeout(timer);
  const wasStale=stale;
  const requestController=new AbortController();controller=requestController;paint();
  try{
   const payload=await request('auto-sources','GET',undefined,requestController.signal);
   if(!active||requestController.signal.aborted)return;
   const values=validateList(payload);
   const snapshots=await Promise.all(values.filter(value=>value.configured).map(async value=>[
    value.source_type,validateSyncStatus(await request('sync/status?'+new URLSearchParams({connection_id:value.connection_id}),
     'GET',undefined,requestController.signal),value.source_type),
   ]));
   if(!active||requestController.signal.aborted)return;
   records.clear();syncSnapshots.clear();
   for(const value of values)records.set(value.source_type,value);
   for(const [type,snapshot] of snapshots){
    const record=records.get(type);
    if(snapshot.schedule&&snapshot.schedule.revision!==record.revision||
     record.run&&snapshot.job_id&&record.run.job_id!==snapshot.job_id)throw new Error('同步任务与配置版本无法对应');
    syncSnapshots.set(type,snapshot);
    record.last_success_at=snapshot.last_success_at;
    record.run=snapshot.status==='idle'?null:{status:snapshot.status,job_id:snapshot.job_id,
     sources_seen:snapshot.sources_seen,items_written:snapshot.items_written,error_code:snapshot.error?.code||null};
   }
   stale=false;
   if(wasStale){message='';warning=false;}
   paint();
   if(values.some(value=>value.run?.status==='running'||value.automatic))timer=setTimeout(load,5000);
  }catch(error){
   if(active&&!requestController.signal.aborted){stale=true;message='状态核查失败：'+error.message;warning=true;paint();}
  }finally{if(controller===requestController)controller=null;}
 }
 async function save(formNode){
  const type=formNode.dataset.autoSource,record=records.get(type),data=new FormData(formNode);
  const config=type==='wechat'?{
   wechat_dir:String(data.get('wechat_dir')).trim(),self_wxid:String(data.get('self_wxid')).trim(),
   lookback_hours:Number(data.get('lookback_hours')),poster_ocr_conversations:listInput(String(data.get('poster_ocr_conversations')||'')),
   node:String(data.get('node')).trim(),
  }:{
   account_dir:String(data.get('account_dir')).trim(),expected_self_id:String(data.get('expected_self_id')).trim(),
   expected_corp_id:String(data.get('expected_corp_id')).trim(),expected_corp_name:String(data.get('expected_corp_name')).trim(),
   groups_only:true,allowed_conversations:listInput(String(data.get('allowed_conversations')||'')),
   lookback_hours:Number(data.get('lookback_hours')),poster_ocr_conversations:listInput(String(data.get('poster_ocr_conversations')||'')),
  };
  const payload={config,automatic:record.access.adapter_available?data.has('automatic'):record.automatic,
   interval_seconds:Number(data.get('interval_seconds')),revision:record.revision,consent:data.has('consent')};
  busy=true;paint();
  try{
   await request('auto-sources/'+type,'PUT',payload,controller?.signal);
   await load();
   if(!stale)note('配置已保存。读取器就绪前不会启动本机同步。');
  }catch(error){
   await load();
   if(active)note('保存结果需核查：'+error.message+'。已重新读取状态，请确认配置后再操作。',true);
  }finally{busy=false;if(active)paint();}
 }
 async function action(button){
  const type=button.dataset.autoCatalog||button.dataset.autoSync||button.dataset.autoStop;
  if(button.hasAttribute('data-auto-refresh')||button.hasAttribute('data-auto-reload')){void load();return;}
  if(!type||busy||stale)return;
  const record=records.get(type);busy=true;paint();
  try{
   if(button.hasAttribute('data-auto-catalog')){
    const result=await request('auto-sources/'+type+'/catalog','POST',{},controller?.signal);
    if(result.source_type!==type||result.data_mode!=='real'||!Number.isInteger(result.groups)||result.groups<0)throw new Error('群目录响应格式无效');
    await load();
    if(active)note(`群目录读取完成，共 ${result.groups} 个授权群。目录预读没有启动消息同步。`);
   }else if(button.hasAttribute('data-auto-stop')){
    await request('auto-sources/'+type+'/stop','POST',{job_id:record.run?.status==='running'?record.run.job_id:null},controller?.signal);
    await load();
    if(active)note('自动同步已暂停；正在运行的任务会在当前读取或单条提取结束后停止。已完成结果保留。');
   }else{
    const reply=await request('sync','POST',{connection_id:type+'-auto'},controller?.signal);
    if(reply.status!=='running'||typeof reply.job_id!=='string'||reply.connection_id!==type+'-auto')throw new Error('同步任务响应与请求不一致');
    await load();
    if(active)note('同步请求已提交，正在核查任务状态。');
   }
  }catch(error){
   await load();
   if(active)note('请求结果需核查：'+error.message+'。刷新状态后再决定是否重试。',true);
  }finally{busy=false;if(active)paint();}
 }
 main.addEventListener('submit',event=>{
  const formNode=event.target;
  if(!active||!formNode.matches('[data-auto-source]'))return;
  event.preventDefault();if(busy||stale)return;
  void save(formNode);
 },{signal:lifetime.signal});
 main.addEventListener('click',event=>{
  const button=event.target.closest('[data-auto-reload],[data-auto-refresh],[data-auto-catalog],[data-auto-sync],[data-auto-stop]');
  if(active&&button&&!button.disabled)void action(button);
 },{signal:lifetime.signal});
 function leave(){active=false;clearTimeout(timer);controller?.abort();controller=null;busy=false;}
 return {render(){if(active)return;leave();active=true;stale=false;message='';warning=false;void load();},leave,dispose(){leave();lifetime.abort();}};
}
