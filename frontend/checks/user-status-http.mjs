import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_STATUS_APP_URL||'http://127.0.0.1:5175/';
const get=async path=>{const response=await fetch(new URL('api'+path,base));assert.equal(response.status,200);return response.json();};
assert.equal((await get('/capabilities')).data_mode,'fixture','Use only an isolated synthetic backend');
const list=await get('/items'),item=list.items.find(item=>item.id.startsWith('item_legacy_fixture-'));
assert.ok(item,'Require the dedicated synthetic fixture item');
const schedules=await get('/schedule'),checks=[],requests=[],errors=[];
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
page.on('pageerror',error=>errors.push(error.message));
page.on('request',request=>{const path=new URL(request.url()).pathname;if(path.startsWith('/api/'))requests.push({method:request.method(),path,body:request.postData()});});
const original=item.user_status;
try{
 await mkdir('checks/artifacts',{recursive:true});
 await page.goto(base+'#inbox/'+encodeURIComponent(item.id),{waitUntil:'networkidle'});
 await page.waitForSelector('#user-status:enabled');
 for(const status of ['interested','ignored','completed','undecided']){
  await page.locator('#user-status').selectOption(status);
  await page.waitForFunction(status=>document.querySelector('#user-status')?.value===status&&!document.querySelector('#user-status')?.disabled&&document.querySelector('#user-status-feedback')?.textContent.includes('已保存'),status);
  const saved=await get('/items/'+encodeURIComponent(item.id));
  assert.equal(saved.user_status,status);assert.equal(saved.revision,item.revision);
  assert.equal(saved.lifecycle_status,item.lifecycle_status);assert.equal(saved.start_at,item.start_at);
  assert.deepEqual(saved.source_ids,item.source_ids);assert.deepEqual(saved.evidence,item.evidence);
  await page.reload({waitUntil:'networkidle'});await page.waitForSelector('#user-status:enabled');
  assert.equal(await page.locator('#user-status').inputValue(),status);
 }
 checks.push('All four statuses PATCH the real fixture backend and persist through reload without changing source revision or lifecycle');
 await page.locator('#user-status').selectOption('interested');
 await page.waitForFunction(()=>document.querySelector('#user-status-feedback')?.textContent.includes('已保存'));
 await page.locator('[data-rail-status="已关注"]').click();await page.waitForSelector('#user-status:enabled');
 assert.equal(await page.locator('.mail-row').count(),1);
 assert.equal(await page.locator('[data-rail-status="已关注"] small').innerText(),'1');
 await page.locator('#user-status').selectOption('completed');
 await page.waitForFunction(()=>document.querySelectorAll('.mail-row').length===0&&document.activeElement?.id==='status-filter');
 assert.equal(await page.locator('.detail h2').count(),0);assert.match(page.url(),/#inbox$/);
 assert.equal(await page.locator('[data-rail-status="已完成"] small').innerText(),'1');
 checks.push('Confirmed changes update sidebar counts, remove a row from the current filter and clear an empty detail with keyboard focus retained');
 await page.locator('#status-filter').selectOption('全部状态');await page.waitForSelector('#user-status:enabled');
 await page.locator('#user-status').focus();await page.keyboard.press('Home');
 await page.waitForFunction(()=>document.querySelector('#user-status')?.value==='undecided'&&!document.querySelector('#user-status')?.disabled);
 assert.equal((await get('/items/'+encodeURIComponent(item.id))).user_status,'undecided');
 assert.equal(await page.evaluate(()=>document.activeElement?.id),'user-status');
 checks.push('Native-select keyboard changes save and restore focus to the status control');
 await page.setViewportSize({width:390,height:844});await page.locator('.mail-row').click();await page.waitForSelector('#user-status:enabled');
 await page.locator('#user-status').selectOption('ignored');
 await page.waitForFunction(()=>document.querySelector('#user-status-feedback')?.textContent.includes('已保存'));
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.locator('[data-theme-choice=light]').click();await page.waitForTimeout(350);
 await page.screenshot({path:'checks/artifacts/user-status-http-mobile.png',fullPage:true});
 await page.locator('.detail [data-list-back]').click();await page.waitForSelector('.inbox-list:visible');
 await page.locator('#status-filter').selectOption('已忽略');assert.equal(await page.locator('.mail-row').count(),1);
 checks.push('390px detail/back/filter and saved status stay consistent without overflow');
 assert.deepEqual(await get('/schedule'),schedules);
 assert.ok(requests.filter(request=>request.method!=='GET').every(request=>request.method==='PATCH'&&request.path===`/api/items/${item.id}/user-status`&&Object.keys(JSON.parse(request.body)).join() ==='user_status'));
 assert.deepEqual(errors,[]);
 checks.push('Only personal-status fields are written; schedules, reminders and external registration are untouched');
 await writeFile('checks/artifacts/user-status-http-results.json',JSON.stringify({result:'passed',checks,scope:'Actual HTTP to a new dedicated fixture DB; no private data, model, mail or sending'},null,2));
 console.log(JSON.stringify({result:'passed',checks},null,2));
}finally{
 // Restore only this synthetic item's original personal status. Never reseed/delete a database.
 const response=await fetch(new URL('api/items/'+encodeURIComponent(item.id)+'/user-status',base),{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({user_status:original})});
 assert.equal(response.status,200);
 await browser.close();
}
