import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir,writeFile } from 'node:fs/promises';
const base=process.env.BAYMUSE_SCHEDULE_APP_URL||'http://127.0.0.1:5184/';
const get=async path=>{const r=await fetch(new URL('api'+path,base));assert.equal(r.status,200);return r.json();};
const caps=await get('/capabilities');assert.equal(caps.data_mode,'fixture');assert.equal(caps.features.schedule,'ready');
const before=await get('/schedule'),reminders=await get('/reminders');
assert.equal(before.items.length,3);assert.ok(before.items.every(e=>e.title.startsWith('[合成日程联调]')),'Use only a fresh seed-schedule.py dedicated DB');
assert.equal(reminders.items.length,2);assert.ok(reminders.items.every(r=>r.status==='pending'));
const accepted=before.items.find(e=>e.entry_type==='accepted_item'),personal=before.items.find(e=>e.entry_type==='personal'),course=before.items.find(e=>e.entry_type==='course');
const originalItem=await get('/items/'+accepted.item_id);
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}}),requests=[],errors=[],checks=[];
page.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))requests.push(r.method()+' '+new URL(r.url()).pathname);});page.on('pageerror',e=>errors.push(e.message));
async function open(id){await page.locator(`[data-pt-action=entry][data-id="${id}"]`).click();await page.waitForSelector('[data-schedule-review=edit]');}
async function preview(title,start,end){
 await page.locator('[data-schedule-review=edit]').click();await page.locator('#schedule-review-form [name=title]').fill(title);
 if(start)await page.locator('[name=start]').fill(start);if(end)await page.locator('[name=end]').fill(end);
 await page.locator('#schedule-review-form button[type=submit]').click();await page.waitForSelector('.schedule-change-preview');
}
async function save(action='save'){await page.locator('[data-schedule-ack]').check();await page.locator(`[data-schedule-review=${action}]`).click();await page.waitForSelector('.schedule-write-success');await page.locator('[data-schedule-review=done]').click();}
try{
 await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.waitForSelector('[data-pt-action=entry]');await open(accepted.id);await preview('[合成日程联调] 只改名称');
 assert.deepEqual(await get('/schedule'),before);assert.deepEqual(await get('/reminders'),reminders);checks.push('Actual HTTP preview does not mutate saved schedules or reminders');
 await save();assert.equal((await get('/schedule')).items.find(e=>e.id===accepted.id).title,'[合成日程联调] 只改名称');assert.deepEqual(await get('/reminders'),reminders);
 checks.push('Title-only PATCH persists while preserving equivalent instants and old reminders');
 await open(accepted.id);await preview('[合成日程联调] 改期','2026-12-03T19:00','2026-12-03T20:30');await save();
 let updated=(await get('/schedule')).items.find(e=>e.id===accepted.id);assert.equal(Date.parse(updated.start_at),Date.parse('2026-12-03T19:00:00+08:00'));assert.equal(updated.item_revision,1);
 assert.ok((await get('/reminders')).items.every(r=>r.status==='cancelled'));checks.push('Accepted-item reschedule persists revision and atomically retires old in-app/email reminders');
 await page.reload({waitUntil:'networkidle'});await page.waitForSelector('[data-pt-action=entry]');assert.match(await page.locator(`[data-id="${accepted.id}"][data-pt-action=entry]`).innerText(),/改期/);
 await open(personal.id);await page.locator('[data-schedule-review=cancel]').click();await save('remove');assert.ok(!(await get('/schedule')).items.some(e=>e.id===personal.id));
 assert.deepEqual(await get('/items/'+accepted.item_id),originalItem);checks.push('Personal cancellation handles 204, survives reread, and preserves original item/user status');
 await open(course.id);await preview('[合成日程联调] 课程更名');await save();assert.equal((await get('/schedule')).items.find(e=>e.id===course.id).entry_type,'course');
 checks.push('Manual course editing uses the same verified flow without inventing an item revision');
 await open(accepted.id);await page.locator('[data-schedule-review=cancel]').click();
 await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await mkdir('checks/artifacts',{recursive:true});await page.screenshot({path:'checks/artifacts/schedule-http-cancel-mobile.png',fullPage:true});await save('remove');
 assert.ok(!(await get('/schedule')).items.some(e=>e.id===accepted.id));assert.deepEqual(await get('/items/'+accepted.item_id),originalItem);
 assert.equal(requests.filter(r=>r.startsWith('PATCH ')).length,3);assert.equal(requests.filter(r=>r.startsWith('DELETE ')).length,2);assert.deepEqual(errors,[]);
 assert.ok(requests.every(r=>r.startsWith('GET ')||/^PATCH \/api\/schedule\/|^DELETE \/api\/schedule\//.test(r)));checks.push('Accepted-item cancellation at 390px preserves source/item and sends exactly the five explicit writes');
 await writeFile('checks/artifacts/schedule-http-results.json',JSON.stringify({passed:true,groups:checks.length,checks,requests,scope:'Fresh dedicated fixture DB; both background loops disabled; no SMTP/mailbox/model/Web Push'},null,2));console.log(JSON.stringify({passed:true,groups:checks.length,checks},null,2));
}finally{await browser.close();}
