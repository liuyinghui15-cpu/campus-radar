/** Source status and explicit per-connection sync live outside the fixture UI. */
export function settingsMenu(active='preferences'){
 return `<nav class="settings-menu api-settings-menu" aria-label="设置分类">${[['account','账户与连接','#settings/account'],['groups','选择群聊','#settings/groups'],['imports','群聊文件同步','#settings/imports'],['auto-sync','本机自动同步','#settings/auto-sync'],['preferences','个人偏好','#settings'],['appearance','外观与体验','#settings/appearance'],['sources','来源与隐私','#settings/sources'],['notifications','消息中心','#settings/notifications'],['push','浏览器推送','#settings/push']].map(([id,label,href])=>`<a href="${href}" ${active===id?'aria-current="page"':''}>${label}</a>`).join('')}</nav>`;
}

export function createConnectionSettings({api,main,e,heading,getSection}){
 const lifetime=new AbortController();
 let disposed=false,active=false,loaded=false,loading=false,generation=0,timer=0;
 let syncTimer=0,syncCheckController=null;
 let connections=null,capabilities=null,connectionError='',capabilityError='',checkedAt=null;
 let syncTarget=null,syncMessage='',syncMessageFor='',syncError=false;
 const statusLabels={not_configured:'未配置',connected:'已连接',syncing:'读取中',error:'读取出错',disconnected:'已断开'};
 const sourceLabels={email:'邮箱',wechat:'微信',wecom:'企业微信',website:'网站',manual:'手动来源'};
 const known=(labels,key,fallback)=>Object.hasOwn(labels,key)?labels[key]:fallback;
 const featureLabels={items:'统一事项',schedule:'个人日程',recommend:'推荐',chat:'Muse 问答',notifications:'消息中心',email_push:'邮件提醒',web_push:'浏览器推送',wechat:'微信来源',wecom:'企业微信来源',website:'网站来源',wechat_import:'微信导出文件同步',wecom_import:'企业微信导出文件同步'};
 const time=value=>value?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value))+' · Asia/Shanghai':'尚无成功读取记录';
 const mode=value=>value==='fixture'?'合成演示数据':value==='real'?'真实数据模式':'数据模式未提供';
 const labelFor=id=>connections?.items.find(item=>item.id===id)?.label||'其他来源';
 function repaint(){if(active&&!disposed)paint();}
 async function load(){
  if(loading||disposed||!active)return;
  clearTimeout(timer);const token=++generation;loading=true;repaint();
  const results=await Promise.allSettled([api.connections(),api.capabilitySnapshot()]);
  if(disposed||token!==generation)return;
  const [connectionResult,capabilityResult]=results;
  if(connectionResult.status==='fulfilled'){connections=connectionResult.value;connectionError='';}
  else connectionError=connectionResult.reason.status===404?'当前后端未提供来源状态接口。':connectionResult.reason.message;
  if(capabilityResult.status==='fulfilled'){capabilities=capabilityResult.value;capabilityError='';}
  else capabilityError=capabilityResult.reason.status===404?'当前后端未提供能力说明；未列出的功能不可视为可用。':capabilityResult.reason.message;
  checkedAt=new Date().toISOString();loading=false;loaded=true;repaint();
  if(active&&!connectionError&&connections?.items.some(item=>item.status==='syncing'))timer=setTimeout(load,5000);
 }
 function render(section){
  const entering=section==='sources'&&!active;
  if(section!=='sources')leave();
  else active=true;
  if(entering)void checkResult();
  if(active&&!loading){void load();return;}
  paint(section);
 }
 function paint(section=getSection()){
  if(disposed)return;
  const content=section==='appearance'?`<h2>外观与体验</h2><div class="setting-row"><div>深色与浅色<p>通过右下角主题开关切换，选择保存在当前浏览器。</p></div><span class="tag">可用</span></div>`:sourceContent();
  main.innerHTML=`<section class="page connection-settings">${heading('设置')}<div class="settings-grid">${settingsMenu(section)}<section class="settings-section" aria-label="${section==='appearance'?'外观与体验':'来源与隐私'}">${content}</section></div></section>`;
 }
 function connectionRow(item,stale,modeMismatch,globallySyncing){
  const eligible=['email','website'].includes(item.source_type)||['wechat-file','wecom-file'].includes(item.id);
  const canSync=eligible&&connections.data_mode==='real'&&!stale&&!modeMismatch&&!loading&&!globallySyncing&&!syncTarget&&['connected','error','disconnected'].includes(item.status);
  const statusText=item.status==='disconnected'&&eligible&&!item.last_success_at?'待首次同步':known(statusLabels,item.status,'未知状态');
  let actionLabel=canSync&&statusText==='待首次同步'?'开始首次同步':'同步此来源';
  if(!eligible)actionLabel='暂未开放';
  else if(connections.data_mode==='fixture')actionLabel='真实模式下可同步';
  else if(globallySyncing)actionLabel='正在同步';
  const action=syncTarget?.connectionId===item.id
   ? syncTarget.submitting?'<button class="secondary" disabled>正在提交…</button>':`<button class="secondary" data-sync-check="${e(item.id)}">核查结果</button>`
   : `<button class="secondary" data-sync-start="${e(item.id)}" ${canSync?'':'disabled'}>${actionLabel}</button>`;
  const note=syncMessageFor===item.id&&syncMessage?`<p class="connection-sync-note ${syncError?'is-error':''}" role="status">${e(syncMessage)}</p>`:'';
  return `<article class="setting-row connection-row" data-connection-id="${e(item.id)}"><div class="connection-copy"><h3>${e(item.label||'未命名来源')}</h3><p>${e(known(sourceLabels,item.source_type,'未知来源类型'))} · <span class="connection-status">${stale||modeMismatch?'当前状态待核查（上次：'+e(statusText)+'）':e(statusText)}</span></p><p>最近成功读取：${e(time(item.last_success_at))}</p><p class="connection-coverage">${e(item.coverage_note||'后端未提供覆盖范围，请核查。')}</p>${note}</div>${action}</article>`;
 }
 function sourceContent(){
  const stale=loading||Boolean(connectionError),modeMismatch=!connectionError&&!capabilityError&&connections?.data_mode&&capabilities&&connections.data_mode!==capabilities.data_mode;
  const globallySyncing=Boolean(connections?.items.some(item=>item.status==='syncing'));
  const warning=loading?'正在核查来源状态；以下已有信息为上次快照。':connectionError?'本次读取失败，以下已有信息仅供核查，不能确认当前连接。':'';
  return `<div class="section-top"><h2>来源与隐私</h2><button class="secondary" data-connections-refresh ${loading?'disabled':''}>${loading?'正在读取…':'刷新状态'}</button></div><p class="quiet-note">来源可用后可逐个触发只读同步。刷新状态不会读取新邮件。</p>${loading&&!loaded?'<p class="quiet-note" role="status">正在读取来源与能力说明…</p>':''}${connectionError?`<p class="connection-error" role="alert">${e(connectionError)}</p>`:''}${warning&&connections?`<p class="quiet-note" role="status">${warning}</p>`:''}${modeMismatch?'<p class="connection-error" role="alert">来源与能力接口的数据模式不一致，当前连接情况待核查。</p>':''}${connections?`<p class="quiet-note connection-mode">来源数据：${e(mode(connections.data_mode))}${connections.data_mode==='fixture'?' · 不代表真实邮箱已连接':''}</p><div class="connection-list">${connections.items.length?connections.items.map(item=>connectionRow(item,stale,modeMismatch,globallySyncing)).join(''):'<p class="quiet-note">后端未返回任何来源；这不代表已连接且没有新消息。</p>'}</div>`:''}${capabilityError?`<p class="connection-error" role="alert">${e(capabilityError)}${capabilities?' 上次能力说明已失效，请重新核查。':''}</p>`:''}<h3 class="connection-subheading">可用功能</h3>${capabilities?`<p class="quiet-note">功能数据：${e(mode(capabilities.data_mode))}。功能就绪不代表已连接账号或已验证真实发送。</p><dl class="connection-features">${Object.entries(featureLabels).map(([key,label])=>`<div><dt>${label}</dt><dd>${loading?'正在核查':e(known({ready:'服务已提供',not_implemented:'尚未实现',unavailable:'暂不可用'},capabilities.features[key],'未说明'))}</dd></div>`).join('')}</dl>`:!loading?'<p class="quiet-note">暂未取得能力说明。</p>':''}${checkedAt?`<p class="quiet-note">上次状态查询：${e(time(checkedAt))}。此时间不是邮件同步时间。</p>`:''}<h3 class="connection-subheading">数据与隐私</h3><p class="quiet-note">当前为本机单用户应用。来源原文可在来信中核查；邮箱与模型凭据保留在本机配置中。</p><div class="setting-row"><div>断开来源与删除数据<p>当前界面尚未提供这些操作。切换主题、刷新状态不会删除后端数据。</p></div><button class="secondary" disabled>尚未开放</button></div>`;
 }
 async function checkResult(){
  if(!active||disposed||syncCheckController||!syncTarget||syncTarget.submitting)return;
  clearTimeout(syncTimer);
  const {connectionId,jobId}=syncTarget;
  const controller=new AbortController();
  syncCheckController=controller;
  try{
   const snapshot=await api.syncStatus(controller.signal,jobId?connectionId:undefined);
   if(controller.signal.aborted)return;
   if(!jobId){
    if(snapshot.status==='running'&&snapshot.connection_id&&snapshot.job_id){
     syncTarget={connectionId:snapshot.connection_id,jobId:snapshot.job_id};
     syncMessageFor=snapshot.connection_id;
     syncMessage=`后端显示${labelFor(snapshot.connection_id)}有同步运行，无法确认是否由本次点击启动。`;
     syncTimer=setTimeout(checkResult,1500);
    }else{
     syncTarget=null;
     syncMessage='核查未发现进行中的同步，但无法确认本次请求结果。';
    }
    repaint();return;
   }
   if(snapshot.connection_id!==connectionId||snapshot.job_id!==jobId){
    syncTarget=null;syncMessageFor=connectionId;syncError=true;syncMessage='状态与本次任务无法对应；结果仍待核查，未自动重试。';repaint();return;
   }
   if(snapshot.status==='running'){
    syncMessageFor=connectionId;syncError=false;syncMessage=`${labelFor(connectionId)}同步仍在运行。`;
    syncTimer=setTimeout(checkResult,1500);repaint();return;
   }
   if(snapshot.status==='succeeded'){
    syncTarget=null;syncMessageFor=connectionId;syncError=false;syncMessage=`${labelFor(connectionId)}来源读取已完成。`;
   }else if(snapshot.status==='failed'){
    syncTarget=null;syncMessageFor=connectionId;syncError=true;syncMessage=`${labelFor(connectionId)}来源读取失败：${snapshot.error?.message||snapshot.error?.code||'原因未提供'}`;
   }else{
    syncTarget=null;syncMessageFor=connectionId;syncError=true;syncMessage='未找到可对应的同步任务；结果待核查，未自动重试。';
   }
   repaint();if(active)void load();
  }catch{
   if(controller.signal.aborted)return;
   syncMessageFor=connectionId;syncError=true;syncMessage='结果状态读取失败，可稍后再次核查。';repaint();
  }finally{
   if(syncCheckController===controller)syncCheckController=null;
  }
 }
 async function startSync(connectionId){
  if(syncTarget||loading||!active||connections?.data_mode!=='real')return;
  syncTarget={connectionId,submitting:true};syncMessageFor=connectionId;syncError=false;syncMessage='正在提交一次同步请求…';repaint();
  try{
   const reply=await api.sync(connectionId);
   if(reply.status!=='running'||typeof reply.job_id!=='string'||!reply.job_id||typeof reply.connection_id!=='string')throw new Error('同步响应身份不完整');
   syncTarget={connectionId:reply.connection_id,jobId:reply.job_id};syncMessageFor=reply.connection_id;
   syncError=reply.connection_id!==connectionId;
   syncMessage=reply.connection_id===connectionId?`${labelFor(connectionId)}同步已启动。`:`已有${labelFor(reply.connection_id)}同步运行，本次未另行启动。`;
  }catch(error){
   const status=Number(error?.status||0);
   if(status>=400&&status<500){syncTarget=null;syncError=true;syncMessage=error.message||'后端拒绝了同步请求。';repaint();return;}
   syncTarget={connectionId};
   syncMessage='请求结果不确定，可核查当前同步状态。';syncError=true;
  }
  repaint();void checkResult();
 }
 main.addEventListener('click',event=>{
  if(event.target.closest('[data-connections-refresh]'))void load();
  const start=event.target.closest('[data-sync-start]');if(start)void startSync(start.dataset.syncStart);
  if(event.target.closest('[data-sync-check]'))void checkResult();
 },{signal:lifetime.signal});
 function leave(){
  active=false;
  clearTimeout(timer);
  clearTimeout(syncTimer);
  syncCheckController?.abort();
  syncCheckController=null;
 }
 return {render,leave,dispose(){disposed=true;generation++;leave();lifetime.abort();}};
}
