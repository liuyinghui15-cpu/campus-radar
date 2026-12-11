import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Requires an API-mode Vite at 5174 pointing to an isolated fixture backend.
const url = process.env.BAYMUSE_API_APP_URL || 'http://127.0.0.1:5174/';
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = []; page.on('pageerror', error => errors.push(error.message));
const checks = [];
await mkdir('checks/artifacts', { recursive: true });
try {
  // This first case uses real HTTP, not route fixtures.
  await page.goto(`${url}#inbox`, { waitUntil: 'networkidle' });
  await page.waitForSelector('.mail-row');
  assert.match(await page.locator('.demo-badge').innerText(), /API · 合成演示数据/);
  assert.equal(await page.locator('.mail-row').count(), 1);
  assert.equal(await page.locator('[data-item=workshop]').count(), 0);
  const id = await page.locator('.mail-row').first().getAttribute('data-item');
  const detailRequest = page.waitForRequest(request => request.url().includes(`/api/items/${id}`));
  await page.locator('.mail-row').first().click(); await detailRequest;
  await page.waitForURL(new RegExp(`#inbox/${id}$`));
  await page.locator('[data-source]').click();
  assert.ok((await page.locator('.source-body').innerText()).length > 30);
  assert.equal(await page.locator('[data-plan]').isDisabled(), true);
  await page.screenshot({ path: 'checks/artifacts/api-source.png', fullPage: true });
  await page.keyboard.press('Escape');
  checks.push('Real HTTP: items list/detail/source + backend fixture mode and reference time; no demo substitutions');

  const searchRequest = page.waitForRequest(request => request.url().includes('/api/items?') && request.url().includes('NO_MATCH'));
  await page.locator('#inbox-search').fill('NO_MATCH'); await searchRequest;
  await page.waitForSelector('.list-rows .empty');
  assert.equal(await page.locator('.mail-row').count(), 0);
  checks.push('Search reaches the backend, empty response stays empty');

  // Only subsequent error/security cases intercept specific responses.
  await page.route('**/api/capabilities', route => route.fulfill({ status: 404, json: { error: { message: 'missing' } } }));
  await page.goto(`${url}#inbox`, { waitUntil: 'networkidle' });
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('.mail-row'); checks.push('capabilities 404 permits verified legacy endpoints only when capabilities is absent');
  await page.unrouteAll({ behavior: 'wait' });

  await page.route('**/api/capabilities', route => route.fulfill({ status: 503, json: { error: { message: 'CAPABILITIES_UNAVAILABLE' } } }));
  await page.reload({ waitUntil: 'networkidle' });
  assert.match(await page.locator('.inbox-list [role=alert]').innerText(), /CAPABILITIES_UNAVAILABLE/);
  assert.equal(await page.locator('.mail-row').count(), 0);
  checks.push('capabilities non-404 failures remain visible');
  await page.unrouteAll({ behavior: 'wait' });

  await page.route('**/api/items?*', route => route.fulfill({ status: 503, json: { error: { message: 'BACKEND_UNAVAILABLE' } } }));
  await page.reload({ waitUntil: 'networkidle' });
  assert.match(await page.locator('.inbox-list [role=alert]').innerText(), /BACKEND_UNAVAILABLE/);
  assert.equal(await page.locator('.mail-row').count(), 0);
  await page.unrouteAll({ behavior: 'wait' });
  await page.locator('.inbox-list [data-api-retry]').click(); await page.waitForSelector('.mail-row');
  checks.push('List failure shows an error, retry restores API data without fixture fallback');

  await page.route('**/api/sources/*', async route => {
    const response = await route.fetch(), body = await response.json();
    body.body_text = '<img src=x onerror="window.__unsafe=true"> 原文安全测试';
    await route.fulfill({ response, json: body });
  });
  await page.reload({ waitUntil: 'networkidle' }); await page.waitForSelector('.mail-row');
  await page.locator('[data-source]').click();
  assert.match(await page.locator('.source-body').innerText(), /<img src=x/);
  assert.equal(await page.locator('.source-body img').count(), 0);
  assert.equal(await page.evaluate(() => Boolean(window.__unsafe)), false);
  await page.unrouteAll({ behavior: 'wait' });
  checks.push('Source HTML is escaped and cannot execute');

  await page.route(`**/api/items/${id}`, async route => {
    const response = await route.fetch(), body = await response.json(); body.action_url = 'javascript:alert(1)';
    await route.fulfill({ response, json: body });
  });
  await page.reload({ waitUntil: 'networkidle' }); await page.waitForSelector('.mail-row');
  await page.locator('.mail-row').first().click();
  await page.waitForFunction(() => document.querySelector('.detail-actions')?.textContent.includes('没有可用入口'));
  assert.equal(await page.locator('.detail-actions a').count(), 0);
  await page.unrouteAll({ behavior: 'wait' });
  checks.push('Unsafe action URL is disabled');

  await page.locator('[data-api-sync]').click();
  await page.waitForSelector('[role=alert]');
  assert.equal(await page.locator('.mail-row').count(), 0);
  checks.push('Backend fixture sync rejection is visible; no fake success');
  assert.deepEqual(errors, []);
  const result = { result: 'passed', checks, scope: 'Isolated synthetic backend + explicitly intercepted failures; no real mail/model/push' };
  await writeFile('checks/artifacts/api-check-results.json', JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result, null, 2));
} finally { await browser.close(); }
