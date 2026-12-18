/** Generated MIME -> production XLSX parser -> DB -> actual HTTP -> source panel. */
import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { promisify } from 'node:util';
import { chromium } from 'playwright';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const backend = resolve(process.env.BAYMUSE_HTTP_BACKEND || resolve(frontend, '../backend'));
const python = process.env.BAYMUSE_HTTP_PYTHON || resolve(frontend, '../backend/.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
assert.ok(existsSync(python), 'Set BAYMUSE_HTTP_PYTHON to a backend Python interpreter');
assert.ok(existsSync(resolve(frontend, 'dist/index.html')), 'Build with VITE_DATA_MODE=api first');
const state = await mkdtemp(resolve(tmpdir(), 'baymuse-synthetic-xlsx-'));
const probe = createServer();
probe.listen(0, '127.0.0.1');
await once(probe, 'listening');
const port = probe.address().port;
await new Promise((done, reject) => probe.close(error => error ? reject(error) : done()));
const base = `http://127.0.0.1:${port}/`;
const server = spawn(python, [resolve(frontend, 'checks/serve-xlsx-sources.py'), '--backend', backend,
  '--state', state, '--dist', resolve(frontend, 'dist'), '--port', String(port)],
{ windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
let startupError;
let serverOutput = '';
server.on('error', error => { startupError = error; });
server.stdout.on('data', data => { serverOutput += data; });
server.stderr.on('data', data => { serverOutput += data; });
const stopped = once(server, 'close').catch(error => { startupError = error; });
let browser;
const checks = [];
let passed = false;
async function api(path) {
  const response = await fetch(base + 'api/' + path, { signal: AbortSignal.timeout(10000) });
  assert.equal(response.status, 200, path);
  return response.json();
}
try {
  const deadline = Date.now() + 30000;
  while (true) {
    if (startupError) throw startupError;
    if (server.exitCode !== null) throw new Error(serverOutput);
    try {
      if ((await fetch(base + 'api/healthz', { signal: AbortSignal.timeout(500) })).ok) break;
    } catch {}
    if (Date.now() >= deadline) throw new Error('XLSX harness startup timed out\n' + serverOutput);
    await delay(100);
  }
  const manifest = JSON.parse(await readFile(resolve(state, 'manifest.json'), 'utf8'));
  assert.equal(manifest.cases.length, 6);
  const beforeItems = await api('items');
  const beforeSchedule = await api('schedule');
  const beforeReminders = await api('reminders');
  browser = await chromium.launch({ headless: true,
    executablePath: process.env.CHROME_PATH || (existsSync('C:/Program Files/Google/Chrome/Application/chrome.exe')
      ? 'C:/Program Files/Google/Chrome/Application/chrome.exe' : chromium.executablePath()) });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  const requests = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/api/')) requests.push({ method: request.method(), path: url.pathname });
  });
  const labels = { parsed: '已读取', parse_failed: '解析未完成', no_readable_text: '未识别出可读文字',
    mail_text_limit: '超过整封邮件附件文字预算，未纳入提取', text_limit: '文本过长，未读取',
    too_large: '超过 15 MB，未读取' };
  for (const record of manifest.cases) {
    const source = await api('sources/' + record.source_id);
    assert.equal(createHash('sha256').update(source.body_text).digest('hex'), record.body_sha256);
    assert.deepEqual(source.attachments.map(file => ({ id: file.id, name: file.name, mime: file.mime,
      size: file.size, status: file.status, locations: file.segments.map(segment => segment.location) })), record.attachments);
    await page.goto(base + '#inbox/' + record.item_id, { waitUntil: 'networkidle' });
    await page.reload({ waitUntil: 'networkidle' });
    await page.locator('[data-evidence="0"]').click();
    await page.waitForSelector('.source-panel .source-attachments');
    assert.equal(await page.locator('.source-attachments details').count(), record.attachments.length);
    for (let index = 0; index < record.attachments.length; index++) {
      const expected = record.attachments[index];
      const details = page.locator('.source-attachments details').nth(index);
      assert.match(await details.locator('summary').innerText(), new RegExp(labels[expected.status]));
      assert.ok((await details.locator('summary').innerText()).includes(expected.name));
      await details.locator('summary').focus();
      await page.keyboard.press('Enter');
      assert.equal(await details.getAttribute('open'), '');
      assert.equal(await details.locator('p').first().innerText(), `${expected.mime} · ${Math.ceil(expected.size / 1024)} KB`);
      for (const location of expected.locations) assert.ok((await details.innerText()).includes(location));
    }
    assert.equal(await page.locator('.source-body img,.source-body script,.source-attachments img,.source-attachments script').count(), 0);
    assert.equal(await page.evaluate(() => window.xlsxUnsafe), undefined);
    assert.doesNotMatch(await page.locator('.source-attachments').innerText(), /本机识别/);
    if (record.status === 'parsed') {
      assert.equal(await page.locator('.source-body mark').innerText(), manifest.quote);
      const text = await page.locator('.source-body').innerText();
      for (const value of ['B1=46000', 'C1=42', manifest.unsafe_text, '合成报名说明', '第二份同名附件']) assert.ok(text.includes(value));
      assert.doesNotMatch(text, /D1=|6\*7|999\+999/);
      assert.equal(new Set(source.attachments.map(file => file.id)).size, 2);
      assert.equal(source.attachments[0].name, source.attachments[1].name);
    } else {
      assert.equal(await page.locator('.source-body mark').count(), 0);
      assert.match(await page.locator('.source-info').innerText(), /未出现在/);
      assert.ok(!source.body_text.includes(manifest.quote));
    }
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => {
      const panel = document.querySelector('.source-panel');
      return document.documentElement.scrollWidth <= innerWidth && panel.scrollWidth <= panel.clientWidth;
    }), `Expanded attachment metadata must fit a 390px source panel (${record.status})`);
    await page.setViewportSize({ width: 1440, height: 1000 });
    checks.push(`Actual MIME/XLSX parsing, persisted metadata, source HTTP and page status agree for ${record.status}`);
  }
  const normal = manifest.cases[0];
  for (const theme of ['dark', 'light']) {
    await page.goto(base + '#inbox/' + normal.item_id, { waitUntil: 'networkidle' });
    await page.locator(`[data-theme-choice=${theme}]`).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('[data-evidence="0"]').focus();
    await page.keyboard.press('Enter');
    await page.waitForSelector('.source-body mark');
    await page.locator('.source-attachments summary').first().focus();
    await page.keyboard.press('Enter');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.keyboard.press('Escape');
    await page.waitForSelector('.source-panel', { state: 'hidden' });
    await page.setViewportSize({ width: 1440, height: 1000 });
  }
  checks.push('Both themes support keyboard source opening/closing at 390px without horizontal overflow');
  assert.deepEqual(await api('items'), beforeItems);
  assert.deepEqual(await api('schedule'), beforeSchedule);
  assert.deepEqual(await api('reminders'), beforeReminders);
  assert.ok(requests.length > 0);
  assert.ok(requests.every(request => request.method === 'GET'));
  assert.ok(manifest.cases.every(record => requests.some(request => request.path === '/api/sources/' + record.source_id)));
  assert.deepEqual(errors, []);
  checks.push('Reading every actual source stays GET-only and preserves items, schedules and reminders');
  assert.equal(checks.length, 8);
  passed = true;
  console.log(JSON.stringify({ passed, groups: checks.length, checks }, null, 2));
} finally {
  await browser?.close();
  if (server.exitCode === null && server.signalCode === null) {
    if (process.platform === 'win32') await promisify(execFile)('taskkill', ['/PID', String(server.pid), '/T', '/F'], { windowsHide: true });
    else server.kill('SIGKILL');
  }
  await stopped;
  await mkdir(resolve(frontend, 'checks/artifacts'), { recursive: true });
  await writeFile(resolve(frontend, 'checks/artifacts/xlsx-sources-http-results.json'), JSON.stringify({
    passed, checks, state, backend,
    scope: 'Generated MIME/XLSX bytes -> production parser/store/API/UI. Synthetic item drafts, fixture Settings, no mailbox/model/OCR calls.',
  }, null, 2));
}
