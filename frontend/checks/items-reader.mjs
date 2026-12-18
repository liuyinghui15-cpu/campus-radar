import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Controlled v0.2 responses for cases current main cannot ingest yet.
// This complements api-smoke.mjs, which exercises an actual fixture backend.
const base = process.env.BAYMUSE_API_APP_URL || 'http://127.0.0.1:5174/';
const make = (id, kind, extra = {}) => ({
  id, revision: 3, updated_at: '2026-12-07T08:00:00+08:00', kind, relevance: 'unknown',
  title: `合成 ${id}`, summary: '可从原文核查的摘要', category: kind, start_at: null, end_at: null, due_at: null,
  venue: null, eligibility_text: null, action_url: null, lifecycle_status: 'unknown',
  review_status: 'needs_review', review_reasons: ['请核对原文要求'], user_status: 'undecided',
  source_ids: ['s1'], evidence: [], change_info: null, match_info: { time_conflict: 'unknown', eligibility_status: 'unknown', reasons: [] }, ...extra,
});
// Deliberately nonchronological order proves that the browser preserves server order.
const records = [
  make('notice', 'general_notice'),
  make('task', 'learning_task', { due_at: '2026-12-11T17:00:00+08:00', source_ids: ['s1', 's2'], evidence: [{ source_id: 's2', field: 'due_at', quote: '材料须在12月11日17:00前提交' }, { source_id: 's2', field: 'title', quote: '第二条合成来源' }] }),
  make('lecture', 'activity', { start_at: '2026-12-09T19:00:00+08:00', end_at: '2026-12-09T20:00:00+08:00', due_at: '2026-12-08T18:00:00+08:00', review_status: 'ready', review_reasons: [], lifecycle_status: 'active' }),
  make('change', 'teaching_change', { start_at: '2026-12-10T14:00:00+08:00' }),
  make('affair', 'campus_affair', { due_at: '2026-12-12T18:00:00+08:00', match_info: { time_conflict: 'unknown', eligibility_status: 'ineligible', reasons: ['仅限指定课程学生'] } }),
];
const sources = {
  s1: { source_id: 's1', subject: '第一条合成来源', channel_label: '合成通知一', sent_at: null, body_text: '<img src=x onerror="window.unsafe=true"> 第一条来源没有材料截止引文。' },
  s2: { source_id: 's2', subject: '第二条合成来源', channel_label: '合成通知二', sent_at: '2026-12-07T07:00:00+08:00', body_text: '完整补充来源。材料须在12月11日17:00前提交。' },
};
let failSource = false, badQuote = false;
sources.s2.attachments = [
  {
    id: 'synthetic-xlsx', name: '合成课程.xlsx',
    mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    size: 2048, status: 'parsed',
    segments: [{ location: '工作表 截止表', method: 'text', text: 'A1=材料须在12月11日17:00前提交\nB1=46000\nC1=42' }],
  },
  {
    id: 'synthetic-budget', name: '预算外.xlsx',
    mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    size: 2048, status: 'mail_text_limit', segments: [],
  },
  {
    id: 'synthetic-ocr', name: '合成扫描.pdf', mime: 'application/pdf', size: 1024, status: 'parsed',
    segments: [{ location: '第 1 页', method: 'ocr', text: '合成扫描文字' }],
  },
];
sources.s2.body_text = '[附件 合成课程.xlsx / 工作表 截止表]\nA1=材料须在12月11日17:00前提交\nB1=46000\nC1=42';
const paths = [], errors = [], results = [];
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on('pageerror', error => errors.push(error.message));
await page.route('**/api/**', async route => {
  const url = new URL(route.request().url()), path = url.pathname; paths.push(path);
  let json, status = 200;
  if (path === '/api/capabilities') json = { data_mode: 'fixture', features: { items: 'not_implemented', source_details: 'ready' } };
  else if (path === '/api/sync/status') json = { status: 'idle', mode: 'fixture', last_success_at: null, demo_reference_at: '2026-12-07T08:00:00+08:00', error: null };
  else if (path === '/api/items') json = { items: records.filter(item => !url.searchParams.get('q') || item.title.includes(url.searchParams.get('q'))), data_mode: 'fixture', total: records.length, last_sync_at: null };
  else if (path.startsWith('/api/items/')) {
    const id = path.split('/').at(-1); if (id === 'lecture') await new Promise(resolve => setTimeout(resolve, 250));
    json = records.find(item => item.id === id); if (!json) { status = 404; json = { error: { message: 'ITEM_NOT_FOUND' } }; }
    else if (id === 'task' && badQuote) json = { ...json, evidence: [{ source_id: 's2', field: 'due_at', quote: '来源里没有这句话' }] };
  } else if (path.startsWith('/api/sources/')) {
    const id = path.split('/').at(-1); json = sources[id];
    if (failSource || !json) { status = 503; json = { error: { message: 'SOURCE_UNAVAILABLE' } }; }
  } else { status = 501; json = { error: { message: 'UNEXPECTED_ENDPOINT' } }; }
  await route.fulfill({ status, json });
});
async function choose(id) {
  await page.locator(`[data-item="${id}"]`).click();
  await page.waitForFunction(id => document.querySelector('.detail h2')?.textContent === `合成 ${id}`, id);
}
try {
  await page.goto(`${base}#inbox`, { waitUntil: 'networkidle' });
  await page.waitForSelector('.detail h2');
  assert.deepEqual(await page.locator('.mail-row').evaluateAll(rows => rows.map(row => row.dataset.item)), records.map(item => item.id));
  assert.match(await page.locator('.list-end').innerText(), /其他类别尚未接入/);
  await choose('affair');
  assert.match(await page.locator('.review-note').innerText(), /仅限指定课程学生/);
  assert.match(await page.locator('.review-note').innerText(), /资格不符合/);
  results.push('Five item kinds are readable; server order and incomplete-ingestion capability remain honest');

  await page.locator('[data-filter="任务"]').click(); await page.waitForSelector('.detail h2');
  assert.equal(await page.locator('.mail-row').count(), 1);
  const taskFact = await page.locator('.detail-facts .fact').first().innerText();
  assert.match(taskFact, /提交截止/); assert.match(taskFact, /17:00/); assert.doesNotMatch(taskFact, /活动时间/);
  assert.match(await page.locator('.review-note').innerText(), /冲突未知/);
  results.push('Task deadline stays separate from start time; unknown conflict and eligibility remain explicit');

  await page.locator('[data-evidence="0"]').click(); await page.waitForSelector('.source-body mark');
  assert.equal(await page.locator('.source-body mark').innerText(), '材料须在12月11日17:00前提交');
  assert.match(await page.locator('.source-panel h3').innerText(), /第二条/);
  assert.ok(paths.includes('/api/sources/s2'));
  results.push('Evidence opens its own source_id and highlights only the matching quote');
  await page.locator('[data-source-close]').click();
  await page.locator('[data-evidence="0"]').click();
  await page.waitForSelector('.source-body mark');
  const attachmentDetails = page.locator('.source-panel .source-attachments details');
  await attachmentDetails.nth(0).locator('summary').click();
  assert.match(await attachmentDetails.nth(0).innerText(),/工作表 截止表/);
  assert.match(await page.locator('.source-body').innerText(),/B1=46000\s+C1=42/);
  assert.doesNotMatch(await attachmentDetails.nth(0).innerText(),/本机识别/);
  assert.match(await attachmentDetails.nth(1).innerText(),/超过整封邮件附件文字预算/);
  await attachmentDetails.nth(2).locator('summary').click();
  assert.match(await attachmentDetails.nth(2).innerText(),/本机识别，需人工核对/);
  assert.equal(await page.locator('.source-body mark').first().innerText(),'材料须在12月11日17:00前提交');
  results.push('XLSX source-panel worksheet/cell values retain raw date serials, whole-mail budget status and neighboring OCR review labels');
  await page.locator('[data-source-close]').click();
  await page.locator('[data-evidence="1"]').click(); await page.waitForSelector('.source-panel h3 mark');
  assert.equal(await page.locator('.source-panel h3 mark').innerText(), '第二条合成来源');
  assert.equal(await page.locator('.source-body mark').count(), 0);
  assert.doesNotMatch(await page.locator('.source-info').innerText(), /未出现在/);
  results.push('A title-only quote highlights the matching source title');
  await page.locator('[data-source-close]').click();
  await page.locator('[data-source-id="s1"]').click(); await page.waitForSelector('.source-body');
  assert.match(await page.locator('.source-body').innerText(), /<img/);
  assert.equal(await page.locator('.source-body img').count(), 0);
  assert.equal(await page.evaluate(() => Boolean(window.unsafe)), false);
  results.push('Multiple sources are individually accessible and source markup remains plain text');

  failSource = true;
  await page.reload({ waitUntil: 'networkidle' }); await page.waitForSelector('.detail h2');
  assert.equal(await page.locator('.mail-row').count(), 5);
  await page.locator('[data-source]').click(); await page.waitForSelector('.source-panel [role=alert]');
  assert.match(await page.locator('.source-panel').innerText(), /SOURCE_UNAVAILABLE/);
  failSource = false; await page.locator('[data-source-retry]').click(); await page.waitForSelector('.source-body');
  results.push('Source failure does not erase list/detail and can be retried independently');
  await page.locator('[data-source-close]').click();

  await page.locator('[data-item=lecture]').click();
  await page.locator('[data-item=change]').click();
  await page.waitForFunction(() => document.querySelector('.detail h2')?.textContent === '合成 change');
  await page.waitForTimeout(400);
  assert.equal(await page.locator('.detail h2').innerText(), '合成 change');
  results.push('Slow earlier detail responses cannot replace the latest selection');

  await page.evaluate(() => { location.hash = 'inbox/missing'; });
  await page.waitForSelector('.detail [role=alert]');
  assert.match(await page.locator('.detail').innerText(), /ITEM_NOT_FOUND/);
  assert.equal(await page.locator('.mail-row').count(), 5);
  results.push('Missing detail shows an error instead of silently opening the first item');

  badQuote = true;
  await page.evaluate(() => { location.hash = 'inbox/task'; });
  await page.waitForFunction(() => document.querySelector('.detail h2')?.textContent === '合成 task');
  await page.locator('[data-evidence="0"]').click(); await page.waitForSelector('.source-info');
  assert.equal(await page.locator('.source-body mark').count(), 0);
  assert.match(await page.locator('.source-info').innerText(), /未出现在/);
  results.push('Unmatched quote warns without fabricating a highlight');

  await page.keyboard.press('Escape');
  await page.locator('[data-list-back]').evaluate(button => button.click());
  await page.locator('#inbox-search').fill('NO_MATCH');
  await page.waitForFunction(() => document.querySelector('.list-rows .empty')?.textContent.includes('没有找到'));
  await page.locator('[data-reset]').click(); await page.waitForSelector('.mail-row');
  assert.equal(await page.locator('.mail-row').count(), 5);
  results.push('Clearing an empty API search reloads data instead of retaining stale results');
  badQuote = false;
  await page.setViewportSize({ width: 390, height: 844 });
  // The preceding case intentionally supplied a bad quote. Start a fresh
  // document so its pending detail response cannot leak into this mobile case.
  await page.reload({ waitUntil: 'networkidle' });
  await choose('task');
  await page.waitForFunction(() => document.querySelector('[data-evidence="0"] q')?.textContent === '材料须在12月11日17:00前提交');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.screenshot({ path: 'checks/artifacts/items-mobile-detail.png', fullPage: true });
  await page.locator('[data-evidence="0"]').click(); await page.waitForSelector('.source-body mark');
  assert.equal(await page.locator('.source-body mark').innerText(), '材料须在12月11日17:00前提交');
  await page.keyboard.press('Escape'); await page.locator('[data-list-back]').click();
  await page.waitForSelector('.mail-row', { state: 'visible' });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  results.push('API mobile list/detail/source/back works without horizontal overflow');
  assert.equal(paths.some(path => path.startsWith('/api/events')), false);
  assert.deepEqual(errors, []);
  await mkdir('checks/artifacts', { recursive: true });
  await writeFile('checks/artifacts/items-reader-results.json', JSON.stringify({ result: 'passed', results, mode: 'Explicitly intercepted synthetic v0.2 responses; no real model or email' }, null, 2));
  console.log(JSON.stringify({ result: 'passed', results }, null, 2));
} finally { await browser.close(); }
