import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import {chromium} from 'playwright';

const worker=await readFile(new URL('../public/baymuse-push-worker.js',import.meta.url),'utf8');
const origin='https://baymuse.example';
const handlers={},windows=[],shown=[];
let itemStatus=200,fetched=[],appClients=[];
runInNewContext(worker,{
 URL,AbortSignal,
 self:{location:{origin},registration:{showNotification:async(title,options)=>shown.push({title,options})},addEventListener:(type,fn)=>{handlers[type]=fn;}},
 clients:{matchAll:async()=>appClients,openWindow:async url=>windows.push(url)},
 fetch:async(path)=>{fetched.push(path);return {status:itemStatus};},
});
async function fire(type,fields){
 let promise;
 handlers[type]({...fields,waitUntil:value=>{promise=value;}});
 await promise;
}
const itemId='课程/变更',encodedId=encodeURIComponent(itemId);
const payload={title:'事项提醒',body:'去核对原文',tag:'reminder-r1',url:'/#inbox/'+encodedId,data:{kind:'reminder',item_id:itemId,reminder_id:'r1'}};
await fire('push',{data:{json:()=>payload}});
assert.equal(shown[0].options.tag,'reminder-r1');
let closed=0;
await fire('notificationclick',{notification:{data:shown[0].options.data,close:()=>{closed++;}}});
assert.equal(closed,1);
assert.equal(windows.pop(),origin+payload.url);
assert.deepEqual(fetched,['/api/items/'+encodedId]);
let navigated='',focused=false;
appClients=[{url:origin+'/#today',navigate:async url=>{
 navigated=url;
 return {focus:async()=>{focused=true;}};
}}];
await fire('notificationclick',{notification:{data:shown[0].options.data,close(){}}});
assert.equal(navigated,origin+payload.url);
assert.equal(focused,true);
assert.equal(windows.length,0,'an existing app window is reused');
appClients=[];
itemStatus=404;
await fire('notificationclick',{notification:{data:shown[0].options.data,close(){}}});
assert.equal(windows.pop(),origin+'/#settings/notifications');
await fire('push',{data:{json:()=>({...payload,url:'https://outside.example/'})}});
await fire('notificationclick',{notification:{data:shown[1].options.data,close(){}}});
assert.equal(windows.pop(),origin+'/#settings/notifications');
console.log('Worker validates the same-origin destination, falls back on missing items, and never writes read status');

const base=process.env.BAYMUSE_CONNECTION_APP_URL||'http://127.0.0.1:5175/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const publicKey=Buffer.concat([Buffer.from([4]),Buffer.alloc(64,1)]).toString('base64url');
const device={id:'sub_'+'1'.repeat(20),status:'active',created_at:'2026-12-16T12:00:00+08:00',failure_count:0};
try{
 const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[],writes=[];
 let devices=[],serverReady=true,losePost=false;
 page.on('pageerror',error=>errors.push(error.message));
 await page.addInitScript(()=>{
  let permission='default',current=null;
  window.pushTest={prompts:0,subscribes:0,revocations:0,deny:false};
  Object.defineProperty(Notification,'permission',{get:()=>permission});
  Notification.requestPermission=async()=>{
   window.pushTest.prompts++;
   permission=window.pushTest.deny?'denied':'granted';
   return permission;
  };
  PushManager.prototype.getSubscription=async()=>current;
  PushManager.prototype.subscribe=async function(options){
   if(options.userVisibleOnly!==true||options.applicationServerKey.length!==65)throw new Error('Invalid subscription args');
   window.pushTest.subscribes++;
   current={options:{applicationServerKey:options.applicationServerKey.buffer},
    toJSON:()=>({endpoint:'https://push.example/device',expirationTime:null,keys:{p256dh:'synthetic1',auth:'synthetic2'}}),
    unsubscribe:async()=>{current=null;window.pushTest.revocations++;return true;},
   };
   return current;
  };
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),{pathname}=new URL(request.url()),method=request.method();
  if(pathname==='/api/capabilities')return route.fulfill({json:{data_mode:'fixture',features:{items:'ready',web_push:serverReady?'ready':'unavailable'}}});
  if(pathname==='/api/sync/status')return route.fulfill({json:{status:'idle',mode:'fixture'}});
  if(pathname==='/api/items')return route.fulfill({json:{items:[],data_mode:'fixture'}});
  if(pathname==='/api/web-push/config')return route.fulfill({json:{public_key:publicKey}});
  if(pathname==='/api/web-push/subscriptions'&&method==='GET')return route.fulfill({json:{items:devices,total:devices.length}});
  if(pathname==='/api/web-push/subscriptions'&&method==='POST'){
   writes.push({method,body:request.postDataJSON()});
   devices=[device];
   if(losePost){losePost=false;return route.abort();}
   return route.fulfill({status:201,json:{subscription:device}});
  }
  if(pathname==='/api/web-push/subscriptions/'+device.id&&method==='DELETE'){
   writes.push({method,pathname});
   devices=[];
   return route.fulfill({status:204});
  }
  return route.fulfill({status:501,json:{error:{message:'UNEXPECTED_ROUTE'}}});
 });
 await page.goto(base+'#settings/push');
 const enable=page.locator('[data-push-action=enable]');
 const refresh=page.locator('[data-push-action=refresh]');
 await page.waitForFunction(()=>document.querySelector('[data-push-action=enable]')?.disabled===false);
 assert.equal(await page.evaluate(()=>window.pushTest.prompts),0);
 assert.equal(writes.length,0);
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await enable.click();
 await page.getByText('此浏览器已订阅。').waitFor();
 assert.equal(await page.evaluate(()=>window.pushTest.prompts),1);
 assert.deepEqual(writes,[{method:'POST',body:{endpoint:'https://push.example/device',expirationTime:null,keys:{p256dh:'synthetic1',auth:'synthetic2'}}}]);
 assert.doesNotMatch(await page.locator('.settings-section').innerText(),/push\.example|synthetic[12]/);
 await page.locator('[data-push-action=remove]').click();
 assert.equal(writes.length,1);
 await page.locator('[data-push-action=confirm]').click();
 await page.getByText('当前没有设备订阅。').waitFor();
 assert.equal(await page.evaluate(()=>window.pushTest.revocations),1);
 assert.deepEqual(writes[1],{method:'DELETE',pathname:'/api/web-push/subscriptions/'+device.id});
 losePost=true;
 await enable.click();
 await page.getByText('此浏览器已有订阅，可重新关联到本应用。').waitFor();
 assert.equal(writes.length,3,'an uncertain save is followed only by state reads');
 await enable.click();
 await page.getByText('此浏览器已订阅。').waitFor();
 assert.equal(writes.length,4);
 assert.equal(await page.evaluate(()=>window.pushTest.subscribes),2,'explicit reconciliation reuses the browser subscription');
 await page.locator('[data-push-action=remove]').click();
 await page.locator('[data-push-action=confirm]').click();
 await page.getByText('当前没有设备订阅。').waitFor();
 serverReady=false;
 await refresh.click();
 await page.getByText('当前服务尚未开放浏览器推送。').waitFor();
 assert.ok(await enable.isDisabled());
 serverReady=true;
 await refresh.click();
 await page.waitForFunction(()=>document.querySelector('[data-push-action=enable]')?.disabled===false);
 // Simulate a browser permission that the user has reset outside the page.
 await page.reload();
 await page.evaluate(()=>{window.pushTest.deny=true;});
 await enable.click();
 await page.getByText('通知权限已关闭', {exact:false}).waitFor();
 assert.equal(writes.length,5,'denying permission must not reuse or create a server subscription');
 assert.deepEqual(errors,[]);
 console.log('Settings requests permission only on action, registers the worker, saves or revokes a synthetic device, and handles denial');
}finally{await browser.close();}
