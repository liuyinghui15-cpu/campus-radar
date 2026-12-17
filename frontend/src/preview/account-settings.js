import { settingsMenu } from './connection-settings.js';

async function request(path, method='GET', payload, signal){
 const response=await fetch('/api/'+path,{method,signal:signal?AbortSignal.any([signal,AbortSignal.timeout(45000)]):AbortSignal.timeout(45000),headers:{'Content-Type':'application/json'},body:payload?JSON.stringify(payload):undefined});
 const value=await response.json();
 if(response.status===401)window.dispatchEvent(new Event('baymuse-login-required'));
 if(!response.ok)throw new Error(value.error?.message||value.detail?.error?.message||'读取失败，请重试');
 return value;
}

const fields=[
 ['邮箱读取',[
  ['MAIL_ADDRESS','邮箱地址','email'],['MAIL_PASSWORD','邮箱客户端专用密码','password'],
  ['MAIL_IMAP_HOST','IMAP 服务器','text'],['MAIL_IMAP_PORT','IMAP 端口','number'],
  ['MAIL_FOLDER','读取文件夹','text'],['MAIL_LOOKBACK_DAYS','回看天数','number'],['MAIL_MAX_MESSAGES','每轮最多邮件数','number'],
 ]],
 ['模型服务',[
  ['CAMPUS_RADAR_LLM_BASE_URL','OpenAI 兼容服务地址','url'],['CAMPUS_RADAR_LLM_MODEL','模型名称','text'],['CAMPUS_RADAR_LLM_API_KEY','API Key','password'],
 ]],
 ['邮件提醒',[
  ['SMTP_HOST','SMTP 服务器','text'],['SMTP_PORT','SMTP 端口','number'],['SMTP_USER','发信账号','text'],['SMTP_PASSWORD','SMTP 客户端专用密码','password'],['SMTP_FROM','发件邮箱','email'],['SMTP_TO','本人授权收件邮箱','email'],
 ]],
 ['公开网站', [['CAMPUS_RADAR_WEBSITE_URLS','通知页面地址，多个地址用英文逗号分隔','text']]],
];
const defaults={MAIL_IMAP_HOST:'imap.exmail.qq.com',MAIL_IMAP_PORT:'993',MAIL_FOLDER:'INBOX',MAIL_LOOKBACK_DAYS:'90',MAIL_MAX_MESSAGES:'500',SMTP_PORT:'465',CAMPUS_RADAR_LLM_BASE_URL:'https://api.deepseek.com/v1',CAMPUS_RADAR_LLM_MODEL:'deepseek-chat'};

export function createAccountSettings({main,e,heading}){
 let active=false,controller=null,section='',groups=[],selected=new Set(),busy=false;
 const life=new AbortController();
 function message(text,error=false){const output=main.querySelector('[data-account-feedback]');if(output){output.textContent=text;output.className=error?'pt-error':'quiet-note';}}
 async function render(next){
  active=true;busy=false;section=next;controller?.abort();controller=new AbortController();const signal=controller.signal;
  main.innerHTML=`<section class="page account-settings">${heading(next==='groups'?'选择群聊':'账户与连接')}<div class="settings-grid">${settingsMenu(next)}<div class="settings-section"><p role="status">正在读取…</p></div></div></section>`;
  try{
   if(next==='groups'){
    const result=await request('source-groups','GET',undefined,signal);if(!active||signal.aborted)return;
    groups=result.items;selected=new Set(groups.filter(group=>group.selected).map(group=>group.id));
    main.querySelector('.settings-section').innerHTML=`<h2>关注的群聊</h2><p class="quiet-note">群目录来自已授权导入的群来源。选择会应用于后续导入与提取；已保存的事项可继续核查原文。</p><label class="group-search">搜索群名称<input type="search" data-group-search placeholder="输入群名" /></label><div class="group-toolbar"><button class="secondary" data-group-all>全选当前结果</button><button class="secondary" data-group-none>取消当前结果</button><span data-group-count></span></div><div class="group-list" data-group-list></div><p data-account-feedback role="status"></p><button class="primary" data-group-save>保存群聊选择</button>`;
    paintGroups('');
   }else{
    const account=await request('account/status','GET',undefined,signal);if(!active||signal.aborted)return;
    if(!account.enabled){main.querySelector('.settings-section').innerHTML='<h2>账户与连接</h2><p class="quiet-note">请在真实个人部署中创建账户并填写服务配置。当前为合成演示。</p>';return;}
    const result=await request('account/config','GET',undefined,signal);if(!active||signal.aborted)return;
    main.querySelector('.settings-section').innerHTML=`<form class="personal-time-form" id="account-config-form">${fields.map(([title,inputs])=>`<section class="account-section"><h2>${e(title)}</h2><div class="account-field-grid">${inputs.map(([key,label,type])=>`<label class="pt-field">${e(label)}<input name="${key}" type="${type}" ${type==='number'?`min="1" max="${key==='MAIL_LOOKBACK_DAYS'?3650:key==='MAIL_MAX_MESSAGES'?10000:65535}"`:''} value="${type==='password'?'':e(result.values[key]||defaults[key]||'')}" placeholder="${type==='password'&&result.secrets_configured[key]?'已保存，留空保留原值':''}" autocomplete="${type==='password'?'new-password':'off'}" /></label>`).join('')}</div>${title==='邮箱读取'?'<p class="quiet-note">默认回看 90 天、每轮最多 500 封，可按需要扩大到 3650 天、10000 封。请在邮箱服务中开启 IMAP，使用客户端专用密码。当前仅读取所填文件夹。</p>':''}${title==='模型服务'?`<label class="pt-field">Muse 助理<select name="CAMPUS_RADAR_ASSISTANT"><option value="off" ${result.values.CAMPUS_RADAR_ASSISTANT==='on'?'':'selected'}>关闭</option><option value="on" ${result.values.CAMPUS_RADAR_ASSISTANT==='on'?'selected':''}>开启问答与推荐</option></select></label><p class="quiet-note">开启后按已保存的模型配置提供问答。群聊和邮件内容会发送给你配置的模型服务，请使用本人授权来源。</p>`:''}</section>`).join('')}<p data-account-feedback role="status"></p><div class="account-actions"><button class="primary" type="submit">保存配置</button><button class="secondary" type="button" data-account-test="mail">验证邮箱</button><button class="secondary" type="button" data-account-test="model">验证模型</button><a class="secondary" href="#settings/groups">选择群聊</a><button class="text-link" type="button" data-account-logout>退出登录</button></div><p class="quiet-note">验证使用已保存的配置。填写后的凭据保存在本机配置文件，后续读取仅返回是否配置。</p></form>`;
   }
  }catch(error){if(!signal.aborted&&active)main.querySelector('.settings-section').innerHTML=`<p role="alert" class="pt-error">${e(error.message)}</p><button class="secondary" data-account-reload>重新读取</button>`;}
 }
 function filtered(){const query=main.querySelector('[data-group-search]')?.value.trim().toLocaleLowerCase()||'';return groups.filter(group=>group.label.toLocaleLowerCase().includes(query));}
 function paintGroups(){
  const list=main.querySelector('[data-group-list]');if(!list)return;
  list.innerHTML=filtered().map(group=>`<label class="group-row"><input type="checkbox" data-group-id="${e(group.id)}" ${selected.has(group.id)?'checked':''} ${busy?'disabled':''} /><span><strong>${e(group.label)}</strong><small>${group.source_type==='wechat'?'微信':'企业微信'} · ${group.message_count} 条已导入来源</small></span></label>`).join('')||'<p class="quiet-note">暂无匹配群聊。请先导入本人授权的群消息。</p>';
  main.querySelector('[data-group-count]').textContent=`已选 ${selected.size} / ${groups.length} 个群`;
 }
 main.addEventListener('input',event=>{if(active&&event.target.hasAttribute('data-group-search'))paintGroups();},{signal:life.signal});
 main.addEventListener('change',event=>{if(active&&event.target.hasAttribute('data-group-id')){const id=event.target.dataset.groupId;if(event.target.checked)selected.add(id);else selected.delete(id);main.querySelector('[data-group-count]').textContent=`已选 ${selected.size} / ${groups.length} 个群`; }},{signal:life.signal});
 main.addEventListener('submit',async event=>{
  if(!active||event.target.id!=='account-config-form')return;event.preventDefault();if(busy)return;busy=true;
  const signal=controller.signal;const form=event.target;form.querySelectorAll('button').forEach(button=>button.disabled=true);
  try{await request('account/config','PUT',Object.fromEntries(new FormData(form)),signal);if(!active||signal.aborted)return;form.querySelectorAll('input[type=password]').forEach(input=>{if(input.value)input.placeholder='已保存，留空保留原值';input.value='';});message('配置已保存，当前服务已加载。可继续验证连接。');}
  catch(error){if(active&&!signal.aborted)message(error.message,true);}
  finally{if(!signal.aborted)busy=false;if(active&&!signal.aborted)form.querySelectorAll('button').forEach(button=>button.disabled=false);}
 },{signal:life.signal});
 main.addEventListener('click',async event=>{
  if(!active||busy)return;const button=event.target.closest('button');if(!button)return;
  if(button.hasAttribute('data-account-reload')){void render(section);return;}
  if(button.hasAttribute('data-group-all')||button.hasAttribute('data-group-none')){for(const group of filtered()){if(button.hasAttribute('data-group-all'))selected.add(group.id);else selected.delete(group.id);}paintGroups();return;}
  if(button.hasAttribute('data-account-logout')){try{await request('account/logout','POST',{},controller.signal);window.dispatchEvent(new Event('baymuse-login-required'));}catch(error){if(active)message(error.message,true);}return;}
  if(!button.hasAttribute('data-group-save')&&!button.hasAttribute('data-account-test'))return;
  const signal=controller.signal;busy=true;button.disabled=true;if(section==='groups'){paintGroups();main.querySelectorAll('.group-toolbar button').forEach(value=>value.disabled=true);}
  try{
   if(button.hasAttribute('data-group-save')){const result=await request('source-groups','PUT',{selected_ids:[...selected]},signal);if(!active||signal.aborted)return;groups=result.items;message('群聊范围已保存，后续导入和提取按所选群执行。');}
   else{message('正在验证连接…');const result=await request('account/test','POST',{service:button.dataset.accountTest},signal);if(active&&!signal.aborted)message(result.message,!result.ok);}
  }catch(error){if(active&&!signal.aborted)message(error.message,true);}
  finally{if(!signal.aborted)busy=false;if(active&&!signal.aborted){button.disabled=false;if(section==='groups'){paintGroups();main.querySelectorAll('.group-toolbar button').forEach(value=>value.disabled=false);}}}
 },{signal:life.signal});
 return {render,leave(){active=false;controller?.abort();busy=false;},dispose(){active=false;controller?.abort();life.abort();}};
}
