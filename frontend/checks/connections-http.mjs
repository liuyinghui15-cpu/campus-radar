import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Read-only HTTP integration. Use a dedicated fixture backend; no credentials or private data.
const base=process.env.BAYMUSE_CONNECTION_APP_URL||'http://127.0.0.1:5175/';
const connectionResponse=await fetch(new URL('api/connections',base));
assert.equal(connectionResponse.status,200);
const snapshot=await connectionResponse.json();
assert.equal(snapshot.data_mode,'fixture','This check is only for an isolated synthetic backend');
const capResponse=await fetch(new URL('api/capabilities',base));
assert.equal(capResponse.status,200);
const capabilities=await capResponse.json();
assert.equal(capabilities.data_mode,'fixture');
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const checks=[],errors=[],requests=[];
const page=await browser.newPage({viewport:{width:1440,height:1000}});
page.on('pageerror',error=>errors.push(error.message));
page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))requests.push(request.method()+' '+new URL(request.url()).pathname);});
try{
 await mkdir('checks/artifacts',{recursive:true});
 await page.goto(base+'#settings/sources',{waitUntil:'networkidle'});
 await page.waitForFunction(()=>document.querySelector('[data-connections-refresh]')?.disabled===false);
 assert.equal(await page.locator('.connection-row').count(),snapshot.items.length);
 for(const item of snapshot.items){
  const row=page.locator('.connection-row').filter({has:page.locator('h3',{hasText:item.label})});
  assert.equal(await row.getAttribute('data-connection-id'),item.id);
  assert.ok((await row.innerText()).includes(item.coverage_note));
  const expected={not_configured:'未配置',connected:'已连接',syncing:'读取中',error:'读取出错',disconnected:'已断开'}[item.status]||'未知状态';
  assert.equal(await row.locator('.connection-status').innerText(),expected);
 }
 assert.match(await page.locator('.connection-mode').innerText(),/合成演示数据/);
 assert.equal(await page.locator('.connection-settings [role=alert]').count(),0);
 checks.push('Real HTTP GET /connections maps backend IDs, states and exact coverage without connecting a mailbox');
 const before=requests.filter(value=>value==='GET /api/connections').length;
 await page.locator('[data-connections-refresh]').click();
 await page.waitForFunction(()=>document.querySelector('[data-connections-refresh]')?.disabled===false);
 assert.equal(requests.filter(value=>value==='GET /api/connections').length,before+1);
 checks.push('Refresh actually rereads the fixture backend and performs no synchronization or write');
 if(capabilities.features.schedule==='ready'){
  await page.locator('.api-settings-menu a[href="#settings"]').click();
  await page.waitForSelector('#pt-preferences');
  const field=page.locator('[name=background]'),draft=(await field.inputValue())+' [未保存的合成检查]';
  await field.fill(draft);
  await page.locator('.api-settings-menu a[href="#settings/sources"]').click();
  await page.waitForSelector('.connection-row');
  await page.locator('.api-settings-menu a[href="#settings"]').click();
  await page.waitForSelector('#pt-preferences');
  assert.equal(await page.locator('[name=background]').inputValue(),draft);
  checks.push('Sources and preferences navigation preserves unsaved edits without PATCH');
  await page.locator('.api-settings-menu a[href="#settings/sources"]').click();
  await page.waitForSelector('.connection-row');
 }
 for(const theme of ['dark','light']){
  await page.locator(`[data-theme-choice=${theme}]`).click();
  await page.screenshot({path:`checks/artifacts/connections-http-${theme}.png`,fullPage:true});
 }
 await page.setViewportSize({width:390,height:844});
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.screenshot({path:'checks/artifacts/connections-http-mobile.png',fullPage:true});
 checks.push('Desktop dark/light and 390px mobile render the actual fixture snapshot without overflow');
 assert.ok(requests.every(value=>value.startsWith('GET ')));
 assert.deepEqual(errors,[]);
 await writeFile('checks/artifacts/connections-http-results.json',JSON.stringify({result:'passed',checks,scope:'Actual HTTP to isolated fixture backend; no mailbox, model, writes or sends'},null,2));
 console.log(JSON.stringify({result:'passed',checks},null,2));
}finally{await browser.close();}
