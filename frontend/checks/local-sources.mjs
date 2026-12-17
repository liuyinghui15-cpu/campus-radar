import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';

const base=process.env.BAYMUSE_APP_URL||'http://127.0.0.1:5173/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[],writes=[];
const state={items:['wechat','wecom'].map(source_type=>({source_type,connection_id:source_type+'-file',config:{},configured:false,automatic:false,interval_seconds:300,revision:0,supported:true})),running:false,lost:false,reads:0,delay:null,catalogSource:'wechat'};
page.on('pageerror',error=>errors.push(error.message));
await page.route('**/api/**',async route=>{
 const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
 let status=200,json;
 if(method!=='GET')writes.push({path,method,body:request.postDataJSON()});
 if(path==='/api/account/status')json={enabled:true,registered:true,authenticated:true};
 else if(path==='/api/local-sources')json={items:state.items,data_mode:'real'};
 else if(path.startsWith('/api/local-sources/')&&method==='PUT'){
  const item=state.items.find(value=>path.endsWith(value.source_type));
  const body=request.postDataJSON();Object.assign(item,{config:body.config,automatic:body.automatic,interval_seconds:body.interval_seconds,configured:true,revision:item.revision+1});
  if(state.lost){state.lost=false;return route.abort();}json=item;
 }else if(path.endsWith('/catalog'))json={source_type:state.catalogSource,groups:2,data_mode:'real',messages_seen:5,messages_in_window:2,messages_outside_window:2,messages_without_time:1,messages_duplicate:1};
 else if(path.endsWith('/stop')){state.items[0].automatic=false;state.items[0].revision++;state.running=false;json={automatic:false,stopping:true,job_id:'synthetic-job'};}
 else if(path==='/api/sync'&&method==='POST'){state.running=true;status=202;json={status:'running',job_id:'synthetic-job',connection_id:request.postDataJSON().connection_id};}
 else if(path==='/api/sync/status'){
  state.reads++;if(state.delay)await state.delay;
  json={status:state.running?'running':'idle',job_id:state.running?'synthetic-job':null,connection_id:url.searchParams.get('connection_id')||'email-primary',mode:'real',last_success_at:'2026-12-17T10:00:00+08:00',demo_reference_at:null,error:null,sources_seen:state.running?12:0,items_written:state.running?3:0};
 }else if(path==='/api/capabilities')json={data_mode:'real',features:{items:'ready',schedule:'ready'}};
 else if(path==='/api/items')json={items:[],total:0,data_mode:'real'};
 else if(path==='/api/source-groups')json={items:[]};
 else{status=501;json={error:{message:'SYNTHETIC_UNSUPPORTED'}};}
 await route.fulfill({status,json}).catch(()=>{});
});
try{
 await page.goto(base+'#settings/imports',{waitUntil:'networkidle'});
 const form=page.locator('[data-local-source=wechat]');await form.waitFor();
 assert.equal(await form.locator('[data-local-sync]').isDisabled(),true);
 await form.locator('[name=import_path]').fill('C:\\synthetic\\groups.json');
 await form.locator('[name=account_alias]').fill('synthetic-owner');
 await form.locator('[name=automatic]').check();
 assert.equal(await form.locator('[name=consent]').evaluate(node=>node.validity.valid),false);
 await form.locator('[name=consent]').check();
 await form.locator('button[type=submit]').click();
 await page.getByText('配置已保存。可先读取群目录并保存所选群范围，再同步消息。').waitFor();
 assert.deepEqual(writes[0].body,{config:{import_path:'C:\\synthetic\\groups.json',account_alias:'synthetic-owner',lookback_hours:72},automatic:true,interval_seconds:300,consent:true,revision:0});
 assert.equal(await form.locator('[data-local-sync]').isEnabled(),true);
 assert.equal(await form.locator('[name=consent]').isChecked(),false);
 await form.locator('[data-local-catalog]').click();
 await page.getByText('已读取 2 个群，文件共 5 条，回看范围内可导入 2 条，范围外 2 条，重复 1 条。范围内 1 条缺少发送时间，需核对原消息。可先进入「选择群聊」保存范围，再同步或开启自动检查。').waitFor();
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,0);
 assert.match(await form.locator('[data-local-status]').textContent(),/最近成功时间.*北京时间/);
 state.catalogSource='wecom';
 await form.locator('[data-local-catalog]').click();
 await page.getByText(/群目录读取范围响应无效/).waitFor();
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,0);
 state.catalogSource='wechat';
 await form.locator('[data-local-sync]').click();
 await page.waitForFunction(()=>document.querySelector('[data-local-status=wechat]')?.textContent.includes('读取 12 条来源'));
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,1);
 await form.locator('[data-local-stop]').click();
 await page.getByText('自动检查已暂停。当前任务将在文件读取或单条提取结束后停止，已完成结果保留。').waitFor();
 assert.deepEqual(writes.find(write=>write.path.endsWith('/stop')).body,{job_id:'synthetic-job'});
 state.lost=true;
 await form.locator('[name=consent]').check();
 await form.locator('button[type=submit]').click();
 await page.getByText(/保存结果需核查/).waitFor();
 assert.equal(writes.filter(write=>write.method==='PUT').length,2);
 assert.equal(await form.locator('[name=import_path]').inputValue(),'C:\\synthetic\\groups.json');
 await page.setViewportSize({width:390,height:844});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.locator('.local-export-example summary').click();
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.locator('[data-theme-choice=light]').click();
 await page.waitForTimeout(600);
 await mkdir('checks/artifacts',{recursive:true});
 await page.screenshot({path:'checks/artifacts/local-sources-mobile.png',fullPage:true});
 await page.locator('.settings-menu a[href="#settings/groups"]').click();
 await page.waitForSelector('[data-group-list]');
 const reads=state.reads;await page.waitForTimeout(3500);
 assert.equal(state.reads,reads,'Leaving the page must stop file status polling');
 state.items[0].config.lookback_hours='\"><img src=x onerror=alert(1)>';
 await page.goto(base+'#settings/imports',{waitUntil:'networkidle'});
 await page.getByText('本机来源配置响应格式无效').waitFor();
 assert.equal(await page.locator('.local-source-form').count(),0);
 assert.equal(await page.locator('.settings-section img').count(),0);
 assert.deepEqual(errors,[]);
 await writeFile('checks/artifacts/local-sources-results.json',JSON.stringify({passed:true,checks:['configuration and explicit consent','saved revision reload','single explicit sync','stop with actual job identity','uncertain configuration write reconciles by GET','mobile and light theme','polling stops outside page'],scope:'Synthetic normalized exports only'},null,2));
 console.log('PASS local export configuration, sync, stop, uncertain write, mobile and lifecycle');
}finally{await browser.close();}
