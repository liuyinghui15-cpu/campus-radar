import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Use only the isolated 939c889 fixture backend documented in PERSONAL_TIME_HANDOFF.md.
const base=process.env.BAYMUSE_PERSONAL_APP_URL||'http://127.0.0.1:5175/';
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],checks=[];
page.on('pageerror',error=>errors.push(error.message));
const get=async path=>{const response=await page.request.get(base+'api'+path);assert.equal(response.ok(),true);return response.json();};
const fillManual=async(type,title,start,end)=>{
 await page.locator('[data-pt-action=manual]').click();
 await page.locator('#pt-manual [name=type]').selectOption(type);
 await page.locator('#pt-manual [name=title]').fill(title);
 await page.locator('#pt-manual [name=start]').fill(start);
 await page.locator('#pt-manual [name=end]').fill(end);
 await page.locator('#pt-manual button[type=submit]').click();
 await page.waitForSelector('#plan-content .pt-success');
 await page.locator('[data-close=plan]').click();
};
try{
 await page.goto(base+'#calendar',{waitUntil:'networkidle'});await page.waitForSelector('.personal-time .calendar-layout');
 assert.match(await page.locator('.demo-badge').innerText(),/API · 合成演示数据/);
 assert.equal((await get('/schedule')).items.length,0,'Use a fresh isolated fixture database for this check');
 await fillManual('course','[合成] 联调课程 <b>文本</b>','2026-12-02T18:30','2026-12-02T20:30');
 let schedules=(await get('/schedule')).items;assert.equal(schedules.length,1);assert.equal(schedules[0].entry_type,'course');assert.equal(schedules[0].status,'confirmed');
 assert.equal(await page.locator('.calendar-event b').count(),0);
 checks.push('Actual HTTP creates a timezone-qualified course; schedule text is escaped');

 await page.locator('.settings-link').click();await page.waitForSelector('#pt-preferences');
 await page.locator('[name=interests]').fill('人工智能，设计');await page.locator('[name=goals]').fill('了解校园活动');
 await page.locator('[name=background]').fill('<script>合成背景</script>');await page.locator('[name=quiet]').check();
 await page.locator('[name=quietStart]').fill('22:00');await page.locator('[name=quietEnd]').fill('08:00');
 await page.locator('[data-pt-action=add-interval]').click();
 await page.locator('[name="i0-start"]').fill('2026-12-02T08:00');await page.locator('[name="i0-end"]').fill('2026-12-02T18:00');
 await page.locator('#pt-preferences button[type=submit]').click();
 await page.waitForFunction(()=>document.querySelector('#pt-preference-message')?.textContent.includes('偏好已保存'));
 const preferences=await get('/preferences');assert.deepEqual(preferences.interests,['人工智能','设计']);assert.equal(preferences.quiet_hours.start,'22:00');assert.equal(preferences.quiet_hours.end,'08:00');assert.equal(preferences.available_intervals.length,1);
 await page.reload({waitUntil:'networkidle'});await page.waitForSelector('#pt-preferences');
 assert.equal(await page.locator('[name=interests]').inputValue(),'人工智能，设计');assert.equal(await page.locator('[name=background]').inputValue(),'<script>合成背景</script>');
 checks.push('Preferences, cross-midnight quiet hours and availability persist after reload');

 await page.locator('nav [data-page=inbox]').click();await page.waitForSelector('.detail h2');
 const item=(await get('/items')).items[0];await page.locator('[data-plan]').click();await page.waitForSelector('#pt-acknowledge');
 assert.equal(await page.locator('[data-pt-action=confirm]').isDisabled(),true);assert.match(await page.locator('.plan-warning').innerText(),/联调课程/);
 assert.equal((await get('/schedule')).items.length,1,'Preview must not write schedule');
 await page.locator('#pt-acknowledge').check();await page.locator('[data-pt-action=confirm]').dblclick();await page.waitForSelector('#plan-content .pt-success');
 schedules=(await get('/schedule')).items;const accepted=schedules.filter(entry=>entry.item_id===item.id);
 assert.equal(accepted.length,1);assert.equal(accepted[0].item_revision,item.revision);assert.deepEqual(schedules.map(entry=>entry.status),['confirmed','confirmed']);
 await page.locator('[data-close=plan]').click();await page.locator('[data-plan]').click();await page.waitForFunction(()=>document.querySelector('#plan-content')?.textContent.includes('此事项已有安排'));
 assert.equal(await page.locator('#pt-acknowledge').count(),0);assert.equal((await get('/schedule')).items.length,2);await page.locator('[data-close=plan]').click();
 checks.push('Conflict preview requires explicit acknowledgement; double click and reopen do not duplicate acceptance');

 await page.locator('nav [data-page=calendar]').click();await page.waitForSelector('.personal-time .calendar-layout');
 await fillManual('personal','[合成] 跨夜个人时间','2026-12-03T23:00','2026-12-04T01:00');
 assert.equal(await page.locator('.calendar-event').filter({hasText:'跨夜个人时间'}).count(),2);
 await page.locator('[data-pt-action=next-week]').click();assert.equal(await page.locator('.calendar-event').count(),0);
 await page.locator('[data-pt-action=reference-week]').click();assert.equal(await page.locator('.calendar-event').count(),4);
 await page.reload({waitUntil:'networkidle'});await page.waitForSelector('.calendar-event');assert.equal((await get('/schedule')).items.length,3);
 assert.equal(await page.locator('.deadline-chip').count(),1,'Activity deadline is distinct from the scheduled interval');
 await mkdir('checks/artifacts',{recursive:true});await page.screenshot({path:'checks/artifacts/personal-calendar-desktop.png',fullPage:true});
 checks.push('Cross-midnight segments, deadline lane, week navigation and reload reflect stored schedule');
 await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.screenshot({path:'checks/artifacts/personal-calendar-mobile.png',fullPage:true});await page.locator('.settings-link').click();await page.waitForSelector('#pt-preferences');assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 checks.push('API calendar and preference forms remain usable at 390px');assert.deepEqual(errors,[]);
 await writeFile('checks/artifacts/personal-time-http-results.json',JSON.stringify({result:'passed',checks,scope:'Actual HTTP to isolated B 939c889 fixture database; no real mailbox/model/reminders'},null,2));
 console.log(JSON.stringify({result:'passed',checks},null,2));
}finally{await browser.close();}
