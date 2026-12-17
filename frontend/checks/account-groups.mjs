import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';

const base=process.env.BAYMUSE_APP_URL||'http://127.0.0.1:5173/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[],writes=[];
let registered=false,authenticated=false;
const groups=[{id:'g1',source_type:'wechat',label:'合成通知群',selected:1,message_count:12},{id:'g2',source_type:'wecom',label:'合成课程群',selected:1,message_count:8}];
page.on('pageerror',error=>errors.push(error.message));
await page.route('**/api/**',async route=>{
 const path=new URL(route.request().url()).pathname,method=route.request().method();
 let json,status=200;
 if(method!=='GET')writes.push({path,body:route.request().postDataJSON()});
 if(path==='/api/account/status')json={enabled:true,registered,authenticated};
 else if(path==='/api/account/register'||path==='/api/account/login'){registered=true;authenticated=true;json={authenticated:true};}
 else if(path==='/api/account/logout'){authenticated=false;json={authenticated:false};}
 else if(path==='/api/account/config')json=method==='PUT'?{saved:true}:{values:{MAIL_ADDRESS:'synthetic@example.invalid'},secrets_configured:{MAIL_PASSWORD:true,CAMPUS_RADAR_LLM_API_KEY:true}};
 else if(path==='/api/account/test')json={ok:true,message:'合成连接验证通过'};
 else if(path==='/api/source-groups'){
  if(method==='PUT'){const selected=route.request().postDataJSON().selected_ids;for(const group of groups)group.selected=selected.includes(group.id)?1:0;}
  json={items:groups,saved:true};
 }else if(path==='/api/capabilities')json={data_mode:'real',features:{items:'ready',schedule:'ready',chat:'ready',recommend:'ready'}};
 else if(path==='/api/items')json={items:[],total:0,data_mode:'real'};
 else if(path==='/api/sync/status')json={status:'idle',mode:'real',last_success_at:null,demo_reference_at:null,error:null};
 else{status=501;json={error:{message:'SYNTHETIC_UNSUPPORTED'}};}
 await route.fulfill({status,json}).catch(()=>{});
});
try{
 await page.goto(base,{waitUntil:'networkidle'});
 await page.locator('input[name=display_name]').fill('合成试用用户');
 await page.locator('input[name=password]').fill('synthetic-password');
 await page.locator('input[name=confirm_password]').fill('synthetic-password');
 await page.getByRole('button',{name:'创建个人空间'}).click();
 await page.waitForSelector('#account-config-form');
 assert.equal(await page.locator('input[name=MAIL_PASSWORD]').inputValue(),'');
 assert.match(await page.locator('input[name=MAIL_PASSWORD]').getAttribute('placeholder'),/已保存/);
 await page.locator('input[name=CAMPUS_RADAR_LLM_API_KEY]').fill('synthetic-new-key');
 await page.locator('select[name=CAMPUS_RADAR_ASSISTANT]').selectOption('on');
 await page.getByRole('button',{name:'保存配置',exact:true}).click();
 await page.getByText('配置已保存，当前服务已加载。可继续验证连接。').waitFor();
 assert.equal(writes.find(write=>write.path==='/api/account/config').body.CAMPUS_RADAR_LLM_API_KEY,'synthetic-new-key');
 assert.equal(writes.find(write=>write.path==='/api/account/config').body.CAMPUS_RADAR_ASSISTANT,'on');
 await page.getByRole('button',{name:'验证邮箱',exact:true}).click();
 await page.getByText('合成连接验证通过').waitFor();
 await page.locator('.settings-menu a[href="#settings/groups"]').click();
 await page.waitForSelector('[data-group-id=g1]');
 await page.locator('[data-group-search]').fill('通知');
 await page.locator('[data-group-none]').click();
 assert.equal(await page.locator('[data-group-id=g1]').isChecked(),false);
 await page.locator('[data-group-save]').click();
 await page.getByText('群聊范围已保存，后续导入和提取按所选群执行。').waitFor();
 assert.deepEqual(writes.find(write=>write.path==='/api/source-groups').body,{selected_ids:['g2']});
 await page.locator('[data-group-search]').fill('');
 assert.equal(await page.locator('[data-group-id=g2]').isChecked(),true);
 await page.setViewportSize({width:390,height:844});
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await mkdir('checks/artifacts',{recursive:true});
 await page.screenshot({path:'checks/artifacts/groups-mobile.png',fullPage:true});
 await page.locator('.settings-menu a[href="#settings/account"]').click();
 await page.waitForSelector('#account-config-form');
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.getByRole('button',{name:'退出登录'}).click();
 await page.getByRole('heading',{name:'欢迎回来'}).waitFor();
 await page.locator('input[name=password]').fill('synthetic-password');
 await page.getByRole('button',{name:'登录个人空间'}).click();
 await page.waitForSelector('#account-config-form');
 assert.deepEqual(errors,[]);
 await writeFile('checks/artifacts/account-groups-results.json',JSON.stringify({passed:true,checks:['first-use register and login','write-only configured credentials','save and connection test','filter and persist group scope','390px layout','logout and relogin'],scope:'Synthetic API only'},null,2));
 console.log('PASS account onboarding/configuration/group selection/mobile/logout regression');
}finally{await browser.close();}
