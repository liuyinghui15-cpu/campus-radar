import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base=process.env.BAYMUSE_TODAY_APP_URL||'http://127.0.0.1:5175/';
const read=async path=>{const response=await fetch(new URL('api'+path,base));assert.equal(response.status,200);return response.json();};
const caps=await read('/capabilities');assert.equal(caps.data_mode,'fixture');
const [list,snapshot,schedules]=await Promise.all([read('/items'),read('/sync/status'),caps.features.schedule==='ready'?read('/schedule'):Promise.resolve({items:[]})]);
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}}),requests=[],errors=[],checks=[];
page.on('pageerror',error=>errors.push(error.message));
page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))requests.push(request.method()+' '+new URL(request.url()).pathname);});
try{
 await mkdir('checks/artifacts',{recursive:true});
 await page.goto(base+'#today',{waitUntil:'networkidle'});await page.waitForSelector('.today-welcome');
 assert.match(await page.locator('.demo-badge').innerText(),/合成演示数据/);
 assert.equal(await page.locator('[data-today-reference]').getAttribute('datetime'),snapshot.demo_reference_at);
 const allowedTitles=[...list.items.map(item=>item.title),...schedules.items.map(entry=>entry.title)];
 for(const title of await page.locator('.timeline-row h3,.discovery-card h3').allTextContents())assert.ok(allowedTitles.includes(title),'Every displayed record must belong to actual API input');
 checks.push('Actual fixture HTTP provides every overview record and its fixed reference date');
 const before=requests.filter(request=>request==='GET /api/items').length;
 await page.locator('[data-today-refresh]').click();await page.waitForSelector('.today-welcome');
 assert.ok(requests.filter(request=>request==='GET /api/items').length>before);
 assert.ok(requests.every(request=>request.startsWith('GET ')));
 checks.push('Overview refresh rereads the backend without syncing, saving or changing state');
 const link=page.locator('.timeline-row [data-today-item]').first();
 if(await link.count()){
  const id=await link.getAttribute('data-today-item');await link.click();await page.waitForSelector('.detail h2');
  assert.equal(await page.locator('.detail h2').innerText(),list.items.find(item=>item.id===id).title);
  await page.locator('[data-page=today]').click();await page.waitForSelector('.today-welcome');
 }
 await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.locator('[data-theme-choice=light]').click();await page.waitForTimeout(350);
 await page.screenshot({path:'checks/artifacts/today-http-mobile.png',fullPage:true});
 assert.deepEqual(await read('/schedule'),schedules);
 assert.deepEqual(errors,[]);assert.ok(requests.every(request=>request.startsWith('GET ')));
 checks.push('Actual item navigation and 390px rendering preserve stored schedules and perform GET only');
 await writeFile('checks/artifacts/today-http-results.json',JSON.stringify({result:'passed',checks,scope:'Actual HTTP to dedicated fixture backend; no real email/model or writes'},null,2));
 console.log(JSON.stringify({result:'passed',checks},null,2));
}finally{await browser.close();}
