import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const base = process.env.BAYMUSE_API_APP_URL || 'http://127.0.0.1:5174/';
const quote = '必须核对来源身份的引文', marker = 'WRONG_SOURCE_MUST_NOT_RENDER';
const cases = [];
for (const endpoint of ['items', 'events']) {
  for (const responseId of ['s1', undefined, null, 2, ' s2 ']) {
    cases.push({ endpoint, responseId, action: 'evidence', name: `identity-${String(responseId)}` });
  }
  cases.push({ endpoint, responseId: 's1', action: 'explicit', name: 'explicit-source-mismatch' });
  cases.push({ endpoint, responseId: 's2', action: 'primary', name: 'primary-source-mismatch' });
  cases.push({ endpoint, responseId: 's1', action: 'evidence', failFirst: true, name: 'network-error-then-mismatched-retry' });
}
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const checks = [];
await mkdir('checks/artifacts', { recursive: true });
try {
  for (const test of cases) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [], requested = [];
    const target = test.action === 'primary' ? 's1' : 's2';
    let repaired = false, attempts = 0;
    page.on('pageerror', error => errors.push(error.message));
    const item = { id: 'identity-test', revision: 1, updated_at: '2026-12-07T08:00:00+08:00', kind: 'activity', relevance: 'unknown', title: '合成来源身份检查', summary: '', category: '讲座', start_at: null, end_at: null, due_at: null, registration_deadline: null, venue: null, eligibility_text: null, action_url: null, registration_url: null, lifecycle_status: 'active', review_status: 'needs_review', review_reasons: [], user_status: 'undecided', source_ids: ['s1', 's2'], evidence: [{ source_id: 's2', field: 'start_at', quote }], match_info: {} };
    await page.route('**/api/**', async route => {
      const path = new URL(route.request().url()).pathname;
      let status = 200, json;
      if (path === '/api/capabilities') { status = test.endpoint === 'events' ? 404 : 200; json = status === 404 ? { error: { message: 'MISSING' } } : { data_mode: 'fixture', features: { items: 'ready' } }; }
      else if (path === '/api/sync/status') json = { status: 'idle', mode: 'fixture', last_success_at: null, demo_reference_at: '2026-12-07T08:00:00+08:00', error: null };
      else if (path === `/api/${test.endpoint}`) json = { items: [item], total: 1, mode: 'fixture', data_mode: 'fixture' };
      else if (path === `/api/${test.endpoint}/identity-test`) json = item;
      else if (path.startsWith('/api/sources/')) {
        const id = path.split('/').at(-1); requested.push(id);
        if (id === target) attempts++;
        if (test.failFirst && id === target && attempts === 1) { status = 503; json = { error: { message: 'NETWORK_FAILURE' } }; }
        else if (id === target && !repaired) {
          // All other fields look valid; the quote even exists in the wrong body.
          json = { subject: marker, channel_label: marker, sent_at: null, body_text: `${marker} ${quote}` };
          if (test.responseId !== undefined) json.source_id = test.responseId;
        } else json = { source_id: id, subject: `正确来源 ${id}`, channel_label: `正确来源 ${id}`, sent_at: null, body_text: `${id} 完整合成正文。${quote}` };
      } else { status = 501; json = { error: { message: 'UNEXPECTED_ENDPOINT' } }; }
      await route.fulfill({ status, json });
    });
    try {
      await page.goto(`${base}#inbox`, { waitUntil: 'networkidle' });
      await page.waitForSelector('.detail h2');
      assert.equal((await page.locator('#main').innerText()).includes(marker), false, 'Rejected prefetch must not populate sender metadata');
      if (test.action === 'primary') await page.locator('[data-source]').click();
      else if (test.action === 'explicit') await page.locator('[data-source-id=s2]').click();
      else await page.locator('[data-evidence="0"]').click();
      if (test.failFirst) { await page.waitForSelector('.source-panel [role=alert]'); await page.locator('[data-source-retry]').click(); }
      // A wrong implementation reveals a body immediately, so this fails without a timeout.
      await page.waitForSelector('.source-panel [role=alert], .source-body');
      assert.equal(await page.locator('.source-body').count(), 0, 'Wrong response source must not be displayed');
      assert.equal(await page.locator('.source-panel mark').count(), 0);
      assert.match(await page.locator('.source-panel [role=alert]').innerText(), /来源响应.*不一致/);
      assert.equal((await page.locator('#main').innerText()).includes(marker), false);
      if (test.action === 'primary') assert.equal(attempts, 2, 'Mismatched primary prefetch must not enter cache');
      repaired = true;
      await page.locator('[data-source-retry]').click();
      await page.waitForSelector('.source-body');
      assert.match(await page.locator('.source-panel h3').innerText(), new RegExp(target));
      assert.equal(await page.locator('.source-body mark').count(), test.action === 'evidence' ? 1 : 0);
      assert.equal(requested.at(-1), target, 'Retry must retain the requested source');
      assert.equal((await page.locator('#main').innerText()).includes(marker), false);
      assert.deepEqual(errors, []);
      checks.push(`${test.endpoint}/${test.name}: wrong identity rejected before display/cache; matching retry succeeds`);
    } finally { await page.unrouteAll({ behavior: 'wait' }); await page.close(); }
  }
  await writeFile('checks/artifacts/source-response-identity-results.json', JSON.stringify({ result: 'passed', checks, scope: 'Controlled synthetic responses; no real mailbox/model calls' }, null, 2));
  console.log(JSON.stringify({ result: 'passed', cases: checks.length, checks }, null, 2));
} finally { await browser.close(); }
