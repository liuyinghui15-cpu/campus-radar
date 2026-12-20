import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';

const base=process.env.BAYMUSE_AUTO_SOURCES_APP_URL||'http://127.0.0.1:5175/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const now='2026-12-18T10:00:00+08:00';
const config={
 wechat:{wechat_dir:'',self_wxid:'',lookback_hours:72,poster_ocr_conversations:[],node:'node'},
 wecom:{account_dir:'C:\\Synthetic\\WXWork',expected_self_id:'synthetic-self',expected_corp_id:'synthetic-corp',
  expected_corp_name:'Synthetic Corp',groups_only:true,allowed_conversations:['R:synthetic-group'],
  lookback_hours:72,poster_ocr_conversations:[]},
};
function record(type,changes={}){
 const configured=type==='wecom';
 return {source_type:type,connection_id:type+'-auto',mode:'auto',config:configured?structuredClone(config[type]):{},
  configured,supported:true,readiness:configured?'syncing':'not_configured',automatic:configured,interval_seconds:300,
  revision:configured?1:0,updated_at:configured?now:null,
  access:{client:type==='wechat'?'weixin':'wxwork',requires_admin:true,key_scan:'admin_helper_only',adapter_available:configured},
  group_scope:{total:configured?2:0,selected:configured?2:0,saved:configured},
  schedule:configured?{automatic:true,interval_seconds:300,revision:1,next_check_at:null}:null,
  run:configured?{status:'running',job_id:'synthetic-auto-job',sources_seen:3,items_written:1,error_code:null}:null,
  last_success_at:configured?'2026-12-18T09:00:00+08:00':null,...changes};
}

try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 const state={records:{wechat:record('wechat'),wecom:record('wecom')},apiAvailable:true};
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const request=route.request(),{pathname}=new URL(request.url()),method=request.method();
  if(!state.apiAvailable)return route.abort('internetdisconnected');
  let status=200,json={};
  if(method!=='GET')writes.push({method,path:pathname,body:request.postDataJSON()});
  if(pathname==='/api/account/status')json={enabled:true,registered:true,authenticated:true,display_name:'合成用户'};
  else if(pathname==='/api/capabilities')json={data_mode:'real',features:{items:'ready',schedule:'ready',wechat:'not_implemented',wecom:'not_implemented'}};
  else if(pathname==='/api/connections')json={data_mode:'real',items:[]};
  else if(pathname==='/api/items')json={data_mode:'real',items:[],total:0};
  else if(pathname==='/api/auto-sources'&&method==='GET'){
   json={data_mode:'real',items:[state.records.wechat,state.records.wecom]};
  }
  else if(pathname==='/api/auto-sources/wechat'&&method==='PUT'){
   const body=request.postDataJSON();
   state.records.wechat={...state.records.wechat,config:body.config,configured:true,automatic:body.automatic,
    interval_seconds:body.interval_seconds,revision:body.revision+1,readiness:'adapter_unavailable',
    access:{...state.records.wechat.access,adapter_available:false},group_scope:{total:0,selected:0,saved:false},
    schedule:{automatic:body.automatic,interval_seconds:body.interval_seconds,revision:body.revision+1,next_check_at:null}};
   json=state.records.wechat;
  }else if(pathname==='/api/auto-sources/wechat/catalog'&&method==='POST'){
   status=503;json={error:{code:'AUTO_SOURCE_ADAPTER_UNAVAILABLE',message:'本机自动读取器尚未接入'}};
  }else if(pathname==='/api/auto-sources/wecom/stop'&&method==='POST'){
   state.records.wecom={...state.records.wecom,automatic:false,readiness:'paused',revision:2,
    schedule:{automatic:false,interval_seconds:300,revision:2,next_check_at:null},
    run:{...state.records.wecom.run,status:'failed',error_code:'SYNC_CANCELLED'}};
   json={automatic:false,job_id:'synthetic-auto-job',stopping:true};
  }else if(pathname==='/api/sync'&&method==='POST'){
   const connectionId=request.postDataJSON().connection_id;
   const type=connectionId.replace('-auto','');
   state.records[type]={...state.records[type],readiness:'connected',last_success_at:now,
    run:{status:'succeeded',job_id:'retried-auto-job',sources_seen:2,items_written:1,error_code:null}};
   json={status:'running',job_id:'retried-auto-job',connection_id:connectionId};
  }else if(pathname==='/api/sync/status'){
   const connectionId=new URL(request.url()).searchParams.get('connection_id');
   const current=connectionId?.endsWith('-auto')?state.records[connectionId.replace('-auto','')]:null;
   const run=current?.run;
   json={status:run?.status||'idle',mode:'real',last_success_at:current?.last_success_at||null,
    error:run?.error_code?{code:run.error_code,message:'合成状态'}:null,
    connection_id:connectionId||'email-primary',job_id:run?.job_id||null,sources_seen:run?.sources_seen||0,
    items_written:run?.items_written||0,pending_count:4,schedule:current?.schedule||null};
  }
  else{status=501;json={error:{code:'UNEXPECTED_ROUTE',message:'synthetic route not provided'}};}
  await route.fulfill({status,json}).catch(()=>{});
 });

 await page.goto(base+'#settings/auto-sync',{waitUntil:'networkidle'});
 const wechat=page.locator('[data-auto-source=wechat]');
 await wechat.waitFor();
 await page.getByText('尚未配置').waitFor();
 assert.ok(await page.getByText('自动计划已关闭。').isVisible());
 assert.ok(await wechat.locator('[data-auto-sync]').isDisabled());
 assert.ok(await wechat.locator('[data-auto-catalog]').isDisabled());
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,0);
 await wechat.locator('[name=wechat_dir]').fill('C:\\Synthetic\\WeChat\\db_storage');
 await wechat.locator('[name=self_wxid]').fill('wxid_synthetic');
 await wechat.locator('[name=consent]').check();
 await wechat.locator('button[type=submit]').click();
 await page.getByText('配置已保存。读取器就绪前不会启动本机同步。').waitFor();
 await page.getByText('本机自动读取器尚未接入').waitFor();
 await page.getByText('全来源待提取 4 条。').waitFor();
 assert.equal(writes.find(write=>write.path==='/api/auto-sources/wechat').body.config.self_wxid,'wxid_synthetic');
 assert.equal(writes.find(write=>write.path==='/api/auto-sources/wechat').body.automatic,false);
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,0);

 const wecom=page.locator('[data-auto-source=wecom]');
 await wecom.locator('[data-auto-stop]').click();
 await page.getByText('自动同步已暂停；正在运行的任务会在当前读取或单条提取结束后停止。已完成结果保留。').waitFor();
 assert.deepEqual(writes.find(write=>write.path.endsWith('/wecom/stop')).body,{job_id:'synthetic-auto-job'});
 assert.match(await wecom.innerText(),/同步已停止，自动计划已暂停/);
 await page.waitForFunction(()=>document.querySelector('[data-auto-reload]')?.disabled===false);

 state.records.wechat={...state.records.wechat,readiness:'connected',access:{...state.records.wechat.access,adapter_available:true},
  group_scope:{total:3,selected:2,saved:true}};
 await page.locator('[data-auto-reload]').click();
 await page.waitForFunction(()=>document.querySelector('[data-auto-source=wechat] [data-auto-catalog]')?.disabled===false);
 assert.match(await wechat.innerText(),/已选群 2\/3（范围已保存）/);

 state.records.wechat={...state.records.wechat,readiness:'recovering',run:{status:'failed',job_id:'interrupted-job',sources_seen:1,items_written:0,error_code:'SYNC_INTERRUPTED'}};
 await page.locator('[data-auto-reload]').click();
 await page.getByText('上次运行已中断，等待恢复',{exact:true}).waitFor();

 state.apiAvailable=false;
 await page.locator('[data-auto-reload]').click();
 await page.getByText(/状态核查失败/).waitFor();
 assert.equal(await page.locator('[data-auto-reload]').isDisabled(),false,'offline status can be retried');
 state.apiAvailable=true;
 await page.locator('[data-auto-reload]').click();
 await page.getByText('上次运行已中断，等待恢复',{exact:true}).waitFor();
 await wechat.locator('[data-auto-sync]').click();
 await page.getByText('同步请求已提交，正在核查任务状态。').waitFor();
 assert.equal(writes.filter(write=>write.path==='/api/sync').length,1);
 await page.getByText('最近同步成功',{exact:true}).waitFor();
 await page.setViewportSize({width:390,height:844});
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 const writesBeforeInvalidReadiness=writes.length;
 for(const type of ['wechat','wecom']){
  const previous=structuredClone(state.records[type]);
  for(const readiness of ['key_unavailable','key_scan_denied']){
   state.records[type]={...previous,readiness,access:{...previous.access,adapter_available:true}};
   await page.locator('[data-auto-reload]').click();
   await page.getByText('状态核查失败：本机自动来源状态响应格式无效',{exact:true}).waitFor();
   for(const sourceType of ['wechat','wecom']){
    const sourceForm=page.locator(`[data-auto-source=${sourceType}]`);
    assert.ok(await sourceForm.locator('[data-auto-sync]').isDisabled());
    assert.ok(await sourceForm.locator('[data-auto-catalog]').isDisabled());
    assert.ok(await sourceForm.locator('button[type=submit]').isDisabled());
   }
   assert.equal(writes.length,writesBeforeInvalidReadiness,'Invalid readiness recovery must only read state');
   state.records[type]=structuredClone(previous);
   await page.locator('[data-auto-reload]').click();
   await page.getByText('状态核查失败：本机自动来源状态响应格式无效',{exact:true}).waitFor({state:'detached'});
   await page.waitForFunction(()=>document.querySelector('[data-auto-source=wechat] [data-auto-sync]')?.disabled===false);
  }
 }
 assert.deepEqual(errors,[]);
 await mkdir('checks/artifacts',{recursive:true});
 await writeFile('checks/artifacts/auto-sources-results.json',JSON.stringify({passed:true,
  checks:['adapter-unavailable gate and fail-closed sync','configuration and explicit consent','group scope summary','pause with active job identity','restart interruption state','offline status recovery','manual retry after recovery','390px layout','reject both V2 decode statuses as readiness for both source types without writes'],
  scope:'Synthetic API only. No WeChat/WeCom client or real account was read.'},null,2));
 console.log('PASS auto-source setup, admin gate, group scope, pause, restart state and offline recovery');
}finally{await browser.close();}
