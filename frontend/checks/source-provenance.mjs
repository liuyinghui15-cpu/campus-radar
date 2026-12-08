import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base = process.env.BAYMUSE_API_APP_URL || 'http://127.0.0.1:5174/';
const quote = '此处是两条来源共有的引文';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const cases = [];
for (const endpoint of ['events', 'items']) {
  const values = endpoint === 'events'
    ? [['missing', undefined], ['empty', ''], ['whitespace', '   '], ['null', null], ['foreign', 'other'], ['number', 0]]
    : [['empty', ''], ['whitespace', '   '], ['foreign', 'other']];
  for (const [name, sourceId] of values) cases.push({ endpoint, name, sourceId, sourceIds: ['s1', 's2'], expected: null });
  cases.push({ endpoint, name: 'explicit-second', sourceId: 's2', sourceIds: ['s1', 's2'], expected: 's2' });
}
cases.push({ endpoint: 'events', name: 'single-source-missing', sourceId: undefined, sourceIds: ['s1'], expected: null });
cases.push({ endpoint: 'items', name: 'retry-explicit-second', sourceId: 's2', sourceIds: ['s1', 's2'], expected: 's2', retry: true });
const results = [];
await mkdir('checks/artifacts', { recursive: true });
try {
  for (const test of cases) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const requests = [], errors = [];
    let secondAttempts = 0;
    page.on('pageerror', error => errors.push(error.message));
    const evidence = { field: 'start_at', quote };
    if (test.sourceId !== undefined) evidence.source_id = test.sourceId;
    const item = {
      id: 'source-review', revision: 1, updated_at: '2026-12-07T08:00:00+08:00', kind: 'activity', relevance: 'unknown',
      title: '合成来源归属检查', summary: '', category: '讲座', start_at: null, end_at: null, due_at: null,
      registration_deadline: null, venue: null, eligibility_text: null, action_url: null, registration_url: null,
      lifecycle_status: 'active', review_status: 'needs_review', review_reasons: [], user_status: 'undecided',
      source_ids: test.sourceIds, evidence: [evidence], match_info: { time_conflict: 'unknown', eligibility_status: 'unknown' },
    };
    await page.route('**/api/**', async route => {
      const url = new URL(route.request().url());
      let status = 200, json;
      if (url.pathname === '/api/capabilities') {
        status = test.endpoint === 'events' ? 404 : 200;
        json = status === 404 ? { error: { message: 'CAPABILITIES_MISSING' } } : { data_mode: 'fixture', features: { items: 'ready' } };
      } else if (url.pathname === '/api/sync/status') json = { status: 'idle', mode: 'fixture', last_success_at: null, demo_reference_at: '2026-12-07T08:00:00+08:00', error: null };
      else if (url.pathname === `/api/${test.endpoint}`) json = { items: [item], total: 1, data_mode: 'fixture', mode: 'fixture', last_sync_at: null };
      else if (url.pathname === `/api/${test.endpoint}/source-review`) json = item;
      else if (url.pathname.startsWith('/api/sources/')) {
        const id = url.pathname.split('/').at(-1); requests.push(id);
        if (id === 's2') secondAttempts++;
        if (test.retry && id === 's2' && secondAttempts === 1) { status = 503; json = { error: { message: 'SOURCE_TEMPORARY_FAILURE' } }; }
        else json = { source_id: id, channel_label: `合成来源 ${id}`, subject: `独立原文 ${id}`, sent_at: null, body_text: `${id} 完整正文。${quote}。` };
      } else { status = 501; json = { error: { message: 'UNEXPECTED_ENDPOINT' } }; }
      await route.fulfill({ status, json });
    });
    try {
      await page.goto(`${base}#inbox`, { waitUntil: 'networkidle' });
      await page.waitForSelector('.detail h2');
      const before = [...requests];
      await page.locator('[data-evidence="0"]').click();
      if (test.expected === null) {
        await page.waitForSelector('.source-panel [role=alert]');
        assert.match(await page.locator('.source-panel').innerText(), /引文来源不明确/);
        assert.equal(await page.locator('.source-panel .source-body').count(), 0);
        assert.equal(await page.locator('.source-panel mark').count(), 0);
        assert.equal(await page.locator('[data-source-retry]').count(), 0);
        assert.deepEqual(requests, before, 'Ambiguous citation must not trigger a fallback source request');
      } else {
        if (test.retry) {
          await page.waitForSelector('.source-panel [role=alert]');
          await page.locator('[data-source-retry]').click();
        }
        await page.waitForSelector('.source-body mark');
        assert.match(await page.locator('.source-panel h3').innerText(), /s2/);
        assert.equal(await page.locator('.source-body mark').innerText(), quote);
        assert.deepEqual(requests.slice(before.length), test.retry ? ['s2', 's2'] : ['s2']);
      }
      await page.locator('[data-source-close]').click();
      await page.locator('[data-source]').click();
      await page.waitForSelector('.source-body');
      assert.match(await page.locator('.source-panel h3').innerText(), /s1/);
      assert.equal(await page.locator('.source-body mark').count(), 0, 'Explicit primary-source viewing is not evidence verification');
      if (test.sourceIds.length > 1) {
        await page.locator('[data-source-close]').click();
        await page.locator('[data-source-id=s2]').click();
        await page.waitForSelector('.source-body');
        assert.match(await page.locator('.source-panel h3').innerText(), /s2/);
        assert.equal(await page.locator('.source-body mark').count(), 0);
      }
      assert.deepEqual(errors, []);
      results.push(`${test.endpoint}/${test.name}: citation, primary-source and explicit-source actions remain separate`);
    } finally { await page.unrouteAll({ behavior: 'wait' }); await page.close(); }
  }
  await writeFile('checks/artifacts/source-provenance-results.json', JSON.stringify({ result: 'passed', checks: results, scope: 'Explicitly intercepted synthetic items and legacy events; no real source data' }, null, 2));
  console.log(JSON.stringify({ result: 'passed', cases: results.length, checks: results }, null, 2));
} finally { await browser.close(); }
