/** Source status lives independently of schedule or items availability. */
export function settingsMenu(active='preferences'){
 return `<nav class="settings-menu api-settings-menu" aria-label="设置分类">${[['preferences','个人偏好','#settings'],['appearance','外观与体验','#settings/appearance'],['sources','来源与隐私','#settings/sources'],['notifications','消息中心','#settings/notifications'],['push','浏览器推送','#settings/push']].map(([id,label,href])=>`<a href="${href}" ${active===id?'aria-current="page"':''}>${label}</a>`).join('')}</nav>`;
}

export function createConnectionSettings({api,main,e,heading,getSection}){
 const lifetime=new AbortController();
 let disposed=false,active=false,loaded=false,loading=false,generation=0,timer=0;
 let connections=null,capabilities=null,connectionError='',capabilityError='',checkedAt=null;
 const statusLabels={not_configured:'未配置',connected:'已连接',syncing:'读取中',error:'读取出错',disconnected:'已断开'};
 const sourceLabels={email:'邮箱',wechat:'微信',wecom:'企业微信',website:'网站',manual:'手动来源'};
 const known=(labels,key,fallback)=>Object.hasOwn(labels,key)?labels[key]:fallback;
 const featureLabels={items:'统一事项',schedule:'个人日程',recommend:'推荐',chat:'Muse 问答',notifications:'消息中心',email_push:'邮件提醒',web_push:'浏览器推送',wechat:'微信来源'};
 const time=value=>value?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value))+' · Asia/Shanghai':'尚无成功读取记录';
 const mode=value=>value==='fixture'?'合成演示数据':value==='real'?'真实数据模式':'数据模式未提供';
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
  active=section==='sources';
  clearTimeout(timer);
  if(active&&!loading){void load();return;}
  paint(section);
 }
 function paint(section=getSection()){
  if(disposed)return;
  const content=section==='appearance'?`<h2>外观与体验</h2><div class="setting-row"><div>深色与浅色<p>通过右下角主题开关切换，选择保存在当前浏览器。</p></div><span class="tag">可用</span></div>`:sourceContent();
  main.innerHTML=`<section class="page connection-settings">${heading('设置')}<div class="settings-grid">${settingsMenu(section)}<section class="settings-section" aria-label="${section==='appearance'?'外观与体验':'来源与隐私'}">${content}</section></div></section>`;
 }
 function sourceContent(){
  const stale=loading||Boolean(connectionError),modeMismatch=!connectionError&&!capabilityError&&connections?.data_mode&&capabilities&&connections.data_mode!==capabilities.data_mode;
  const warning=loading?'正在核查来源状态；以下已有信息为上次快照。':connectionError?'本次读取失败，以下已有信息仅供核查，不能确认当前连接。':'';
  return `<div class="section-top"><h2>来源与隐私</h2><button class="secondary" data-connections-refresh ${loading?'disabled':''}>${loading?'正在读取…':'刷新状态'}</button></div><p class="quiet-note">只核查当前来源状态。刷新状态不会读取新邮件。</p>${loading&&!loaded?'<p class="quiet-note" role="status">正在读取来源与能力说明…</p>':''}${connectionError?`<p class="connection-error" role="alert">${e(connectionError)}</p>`:''}${warning&&connections?`<p class="quiet-note" role="status">${warning}</p>`:''}${modeMismatch?'<p class="connection-error" role="alert">来源与能力接口的数据模式不一致，当前连接情况待核查。</p>':''}${connections?`<p class="quiet-note connection-mode">来源数据：${e(mode(connections.data_mode))}${connections.data_mode==='fixture'?' · 不代表真实邮箱已连接':''}</p><div class="connection-list">${connections.items.length?connections.items.map(item=>`<article class="setting-row connection-row" data-connection-id="${e(item.id)}"><div class="connection-copy"><h3>${e(item.label||'未命名来源')}</h3><p>${e(known(sourceLabels,item.source_type,'未知来源类型'))} · <span class="connection-status">${stale||modeMismatch?'当前状态待核查（上次：'+e(known(statusLabels,item.status,'未知状态'))+'）':e(known(statusLabels,item.status,'未知状态'))}</span></p><p>最近成功读取：${e(time(item.last_success_at))}</p><p class="connection-coverage">${e(item.coverage_note||'后端未提供覆盖范围，请核查。')}</p></div></article>`).join(''):'<p class="quiet-note">后端未返回任何来源；这不代表已连接且没有新消息。</p>'}</div>`:''}<h3 class="connection-subheading">可用功能</h3>${capabilityError?`<p class="connection-error" role="alert">${e(capabilityError)}${capabilities?' 上次能力说明已失效，请重新核查。':''}</p>`:capabilities?`<p class="quiet-note">功能数据：${e(mode(capabilities.data_mode))}。功能就绪不代表已连接账号或已验证真实发送。</p><dl class="connection-features">${Object.entries(featureLabels).map(([key,label])=>`<div><dt>${label}</dt><dd>${loading?'正在核查':e(known({ready:'服务已提供',not_implemented:'尚未实现',unavailable:'暂不可用'},capabilities.features[key],'未说明'))}</dd></div>`).join('')}</dl>`:!loading?'<p class="quiet-note">暂未取得能力说明。</p>':''}${checkedAt?`<p class="quiet-note">上次状态查询：${e(time(checkedAt))}。此时间不是邮件同步时间。</p>`:''}<h3 class="connection-subheading">数据与隐私</h3><p class="quiet-note">当前为本机单用户应用。来源原文可在来信中核查；邮箱与模型凭据保留在本机配置中。</p><div class="setting-row"><div>断开来源与删除数据<p>当前界面尚未提供这些操作。切换主题、刷新状态不会删除后端数据。</p></div><button class="secondary" disabled>尚未开放</button></div>`;
 }
 main.addEventListener('click',event=>{if(event.target.closest('[data-connections-refresh]'))void load();},{signal:lifetime.signal});
 return {render,leave(){active=false;clearTimeout(timer);},dispose(){disposed=true;generation++;clearTimeout(timer);lifetime.abort();}};
}
