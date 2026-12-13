import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Read-only verification against B's current, isolated fixture backend.
// This checks honest unavailability, not implemented assistant/model behavior.
const base=process.env.BAYMUSE_MUSE_APP_URL||'http://127.0.0.1:5175/';
const response=await fetch(new URL('api/capabilities',base));
assert.equal(response.status,200);
const capabilities=await response.json();
assert.equal(capabilities.data_mode,'fixture');
assert.equal(capabilities.features.chat,'not_implemented');
assert.equal(capabilities.features.recommend,'not_implemented');
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}}),requests=[],errors=[],checks=[];
page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))requests.push(request.method()+' '+new URL(request.url()).pathname);});
page.on('pageerror',error=>errors.push(error.message));
try{
 await mkdir('checks/artifacts',{recursive:true});
 await page.goto(base+'#muse',{waitUntil:'networkidle'});
 await page.waitForFunction(()=>document.querySelector('[data-muse-check]')?.disabled===false);
 assert.equal(await page.locator('#chat-input').isDisabled(),true);
 assert.match(await page.locator('.composer').innerText(),/尚未开放/);
 assert.match(await page.locator('.assistant-mode').innerText(),/合成演示数据/);
 checks.push('Actual GET capabilities keeps the unimplemented chat visibly disabled');
 await page.locator('[data-muse-mode=recommend]').click();
 assert.equal(await page.locator('#chat-input').isDisabled(),true);
 assert.match(await page.locator('.composer').innerText(),/尚未开放/);
 const before=requests.filter(value=>value==='GET /api/capabilities').length;
 await page.locator('[data-muse-check]').click();
 await page.waitForFunction(()=>document.querySelector('[data-muse-check]')?.disabled===false);
 assert.equal(requests.filter(value=>value==='GET /api/capabilities').length,before+1);
 assert.ok(requests.every(value=>value.startsWith('GET ')));
 assert.equal(requests.some(value=>value.includes('/api/assistant/')),false);
 checks.push('Recommend and explicit capability refresh do not POST to an unavailable assistant');
 for(const theme of ['dark','light']){
  await page.locator(`[data-theme-choice=${theme}]`).click();await page.waitForTimeout(350);
  await page.screenshot({path:`checks/artifacts/muse-http-${theme}.png`,fullPage:true});
 }
 await page.setViewportSize({width:390,height:844});
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.screenshot({path:'checks/artifacts/muse-http-mobile.png',fullPage:true});
 checks.push('Unavailability preserves the approved Muse composition on desktop and mobile');
 assert.deepEqual(errors,[]);
 await writeFile('checks/artifacts/muse-http-results.json',JSON.stringify({result:'passed',checks,scope:'Actual HTTP fixture backend; assistant remains not implemented; no model/mail or writes'},null,2));
 console.log(JSON.stringify({result:'passed',checks},null,2));
}finally{await browser.close();}
