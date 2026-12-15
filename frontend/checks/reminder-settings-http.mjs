import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir,writeFile } from 'node:fs/promises';
const base=process.env.BAYMUSE_REMINDERS_APP_URL||'http://127.0.0.1:5184/';
const get=async path=>{const r=await fetch(new URL('api'+path,base));assert.equal(r.status,200);return r.json();};
const caps=await get('/capabilities');assert.equal(caps.data_mode,'fixture');assert.equal(caps.features.notifications,'ready');
const items=await get('/items'),beforeSchedule=await get('/schedule'),beforeReminders=await get('/reminders');
const task=items.items.find(i=>i.kind==='learning_task'&&i.title==='[合成提醒联调] 项目提交');
assert.ok(task,'Only use a new seed-reminder-settings.py dedicated database');assert.equal(beforeReminders.items.length,0,'Choose a fresh database for each run');
assert.equal(beforeSchedule.items.length,1);assert.equal(beforeSchedule.items[0].title,'[合成提醒联调] 活动安排');
const schedule=beforeSchedule.items[0],originalTask=await get('/items/'+task.id),originalActivity=await get('/items/'+schedule.item_id);
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}}),requests=[],errors=[],checks=[];
page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{const path=new URL(r.url()).pathname;if(path.startsWith('/api/'))requests.push(r.method()+' '+path);});
const idle=()=>page.waitForFunction(()=>document.querySelector('#reminder-dialog [data-rc=refresh]')?.disabled===false);
async function open(id){if(await page.locator('#reminder-dialog[open]').count())await page.locator('[data-rc=close]').click();await page.goto(base+'#inbox/'+encodeURIComponent(id),{waitUntil:'networkidle'});await page.reload({waitUntil:'networkidle'});await page.locator('[data-reminder-settings]').click();await page.waitForSelector('#reminder-form');}
async function preview(){await page.locator('#reminder-form button[type=submit]').click();await page.waitForSelector('[data-rc=create]');}
async function save(){await page.locator('[data-rc-ack]').check();await page.locator('[data-rc=create]').click();await idle();assert.match(await page.locator('#reminder-dialog').innerText(),/提醒已保存/);}
async function cancel(id){await page.locator(`[data-rc-record="${id}"] [data-rc=cancel]`).click();await page.locator('[data-rc-ack]').check();await page.locator('[data-rc=remove]').click();await idle();assert.match(await page.locator('#reminder-dialog').innerText(),/这条提醒已取消/);}
try{
 await open(task.id);assert.equal(await page.locator('[name=schedule]').inputValue(),'');assert.equal(await page.locator('[name=channel] option[value=email]').isDisabled(),true);
 await page.locator('[data-rc=deadline]').click();await preview();assert.deepEqual(await get('/schedule'),beforeSchedule);assert.deepEqual(await get('/reminders'),beforeReminders);
 checks.push('Actual HTTP task deadline preview is read-only, with independent association and unavailable email disabled');
 await save();let reminders=(await get('/reminders')).items;const first=reminders[0];assert.equal(reminders.length,1);assert.equal(first.item_id,task.id);assert.equal(first.schedule_id,null);assert.equal(first.status,'pending');assert.equal(Date.parse(first.due_at),Date.parse(task.due_at));
 await open(task.id);assert.equal(await page.locator(`[data-rc-record="${first.id}"]`).count(),1);await page.locator('[data-rc=deadline]').click();await preview();await save();assert.equal(requests.filter(r=>r==='POST /api/reminders').length,1);
 assert.deepEqual(await get('/schedule'),beforeSchedule);assert.deepEqual(await get('/items/'+task.id),originalTask);
 checks.push('Standalone task reminder persists across reload and exact duplicate settings do not POST again or create a work interval');
 await cancel(first.id);await preview();await page.locator('[data-rc-ack]').check();await page.locator('[data-rc=create]').click();await idle();assert.match(await page.locator('#reminder-dialog').innerText(),/没有重新启用/);
 assert.equal((await get('/reminders')).items[0].status,'cancelled');assert.equal(requests.filter(r=>r==='POST /api/reminders').length,1);
 checks.push('Empty-204 cancellation persists; the cancelled idempotency key cannot silently re-enable the old reminder');
 await page.locator('[name=local]').fill('2099-01-15T18:01:00');await preview();await save();const second=(await get('/reminders')).items.find(r=>r.status==='pending');assert.ok(second);assert.notEqual(second.id,first.id);
 await open(schedule.item_id);await page.locator('[name=schedule]').selectOption(schedule.id);await page.locator('[name=local]').fill('2099-01-15T18:02:00');await preview();await save();
 const associated=(await get('/reminders')).items.find(r=>r.schedule_id===schedule.id);assert.ok(associated);assert.equal(associated.status,'pending');assert.equal(associated.item_revision,schedule.item_revision);
 checks.push('Choosing a new time creates a new reminder, and explicit schedule association saves the actual ID and version');
 await page.locator('[data-rc=close]').click();await page.goto(base+'#settings/notifications',{waitUntil:'networkidle'});await page.waitForSelector(`[data-reminder-id="${second.id}"] [data-reminder-manage]`);
 await page.locator(`[data-reminder-id="${second.id}"] [data-reminder-manage]`).click();await page.waitForSelector('#reminder-form');assert.match(await page.locator('#reminder-dialog').innerText(),/项目提交/);await cancel(second.id);
 reminders=(await get('/reminders')).items;assert.equal(reminders.find(r=>r.id===associated.id).status,'pending');assert.equal(reminders.find(r=>r.id===second.id).status,'cancelled');
 checks.push('Message-center management opens the exact task and cancels only its selected reminder, preserving the other item reminder');
 await open(schedule.item_id);await page.setViewportSize({width:390,height:844});await page.locator(`[data-rc-record="${associated.id}"] [data-rc=cancel]`).click();
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await mkdir('checks/artifacts',{recursive:true});await page.screenshot({path:'checks/artifacts/reminder-settings-http-mobile.png',fullPage:true});
 await page.locator('[data-rc-ack]').focus();await page.keyboard.press('Space');await page.locator('[data-rc=remove]').focus();await page.keyboard.press('Enter');await idle();
 assert.ok((await get('/reminders')).items.every(r=>r.status==='cancelled'));assert.deepEqual(await get('/schedule'),beforeSchedule);assert.deepEqual(await get('/items/'+task.id),originalTask);assert.deepEqual(await get('/items/'+schedule.item_id),originalActivity);
 assert.equal(requests.filter(r=>r==='POST /api/reminders').length,3);assert.equal(requests.filter(r=>r.startsWith('DELETE ')).length,3);assert.deepEqual(errors,[]);
 assert.ok(requests.every(r=>r.startsWith('GET ')||r==='POST /api/reminders'||/^DELETE \/api\/reminders\//.test(r)));
 checks.push('390px keyboard cancellation preserves item/source/schedule state; exactly three POST and three DELETE operations write');
 await writeFile('checks/artifacts/reminder-settings-http-results.json',JSON.stringify({passed:true,groups:checks.length,checks,requests,scope:'Fresh dedicated fixture DB; both loops disabled; no mailbox/model/SMTP/Web Push'},null,2));console.log(JSON.stringify({passed:true,groups:checks.length,checks},null,2));
}finally{await browser.close();}
