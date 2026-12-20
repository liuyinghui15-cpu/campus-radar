/** Real HTTP and process restart checks, using only a temporary synthetic DB. */
import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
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
assert.ok(existsSync(resolve(backend, 'app/auto_sources.py')), 'Select the #102 backend with BAYMUSE_HTTP_BACKEND');
assert.ok(existsSync(resolve(frontend, 'dist/index.html')), 'Build the API-mode frontend first');
assert.ok(existsSync(python), 'Set BAYMUSE_HTTP_PYTHON to a Python interpreter with the backend dependencies');
const state = await mkdtemp(resolve(tmpdir(), 'baymuse-synthetic-auto-'));
await writeFile(resolve(state, 'reader-mode'), 'ready');
const probe = createServer();
probe.listen(0, '127.0.0.1');
await once(probe, 'listening');
const port = probe.address().port;
await new Promise((done, reject) => probe.close(error => error ? reject(error) : done()));
const base = `http://127.0.0.1:${port}/`;
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || (existsSync('C:/Program Files/Google/Chrome/Application/chrome.exe')
    ? 'C:/Program Files/Google/Chrome/Application/chrome.exe' : chromium.executablePath()),
  headless: true,
});
let server;
let stopped;
let serverOutput = '';
const checks = [];
const errors = [];
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on('pageerror', error => errors.push(error.message));
async function until(check, message) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await check()) return;
    await delay(50);
  }
  throw new Error(message);
}
async function start(unavailable = false) {
  server = spawn(python, [resolve(frontend, 'checks/serve-auto-sources.py'),
    '--backend', backend, '--state', state, '--dist', resolve(frontend, 'dist'), '--port', String(port),
    ...(unavailable ? ['--unavailable'] : [])], { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  serverOutput = '';
  server.stdout.on('data', data => { serverOutput += data; });
  server.stderr.on('data', data => { serverOutput += data; });
  stopped = once(server, 'close');
  await until(async () => {
    if (server.exitCode !== null) throw new Error(serverOutput);
    try { return (await fetch(base + 'api/healthz', { signal: AbortSignal.timeout(500) })).ok; }
    catch { return false; }
  }, 'Synthetic API did not start');
}
async function stop() {
  if (!server) return;
  if (server.exitCode === null && server.signalCode === null) {
    // Windows venv python.exe starts a child interpreter. Stop this test tree too.
    if (process.platform === 'win32') await promisify(execFile)('taskkill', ['/PID', String(server.pid), '/T', '/F'], { windowsHide: true });
    else server.kill('SIGKILL');
  }
  await stopped;
  server = undefined;
}
async function api(path, method = 'GET', data, expected = 200) {
  const response = await page.request.fetch(base + 'api/' + path, { method, data });
  assert.equal(response.status(), expected, `${method} ${path}: ${await response.text()}`);
  return response.json();
}
async function records() { return (await api('auto-sources')).items; }
async function open() {
  await page.goto(base + '#settings/auto-sync', { waitUntil: 'networkidle' });
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-auto-source=wechat]').catch(async error => {
    throw new Error((await page.locator('body').innerText()).slice(0, 2000), { cause: error });
  });
}
async function login() {
  await api('account/login', 'POST', { password: 'synthetic-http-only' });
  await open();
}
async function refresh() {
  const response = page.waitForResponse(response => response.url() === base + 'api/auto-sources');
  await page.locator('[data-auto-reload]').click();
  await response;
  await page.waitForFunction(() => document.querySelector('[data-auto-sync=wechat]')?.disabled === false);
  await page.waitForLoadState('networkidle');
}
async function sync(type = 'wechat') {
  await page.locator(`[data-auto-sync=${type}]`).click();
  await until(async () => (await api(`sync/status?connection_id=${type}-auto`)).status !== 'running', 'Sync did not settle');
  await refresh();
}
async function audit() {
  return (await readFile(resolve(state, 'reader.jsonl'), 'utf8')).trim().split('\n').map(line => JSON.parse(line));
}
try {
  await start(true);
  assert.equal((await fetch(base + 'api/auto-sources')).status, 401);
  await api('account/register', 'POST', { display_name: '合成 HTTP 用户', password: 'synthetic-http-only' });
  await open();
  for (const type of ['wechat', 'wecom']) {
    const form = page.locator(`[data-auto-source=${type}]`);
    if (type === 'wechat') {
      await form.locator('[name=wechat_dir]').fill(state);
      await form.locator('[name=self_wxid]').fill('wxid_synthetic_http');
    } else {
      await form.locator('[name=account_dir]').fill(state);
      await form.locator('[name=expected_self_id]').fill('synthetic-self');
      await form.locator('[name=expected_corp_id]').fill('synthetic-corp');
      await form.locator('[name=expected_corp_name]').fill('Synthetic Corp');
      await form.locator('[name=allowed_conversations]').fill('R:notice, R:other');
    }
    await form.locator('[name=consent]').check();
    await form.locator('button[type=submit]').click();
    await page.getByText('配置已保存。读取器就绪前不会启动本机同步。', { exact: true }).waitFor();
    assert.equal(await form.locator('[data-auto-sync]').isDisabled(), true);
    assert.equal(await form.locator('[name=automatic]').count(), 0);
  }
  const saved = await records();
  assert.ok(saved.every(record => record.revision === 1 && record.readiness === 'adapter_unavailable'));
  assert.equal((await api('auto-sources/wechat/catalog', 'POST', undefined, 503)).error.code, 'AUTO_SOURCE_ADAPTER_UNAVAILABLE');
  checks.push('Owner 401 and both real HTTP configuration forms persist with missing-reader actions closed');

  await stop();
  await start();
  await login();
  assert.ok((await records()).every(record => record.revision === 1));
  assert.equal(await page.locator('[data-auto-catalog=wechat]').isDisabled(), false,
    await page.locator('#main').innerText());
  for (const type of ['wechat', 'wecom']) {
    await page.locator(`[data-auto-catalog=${type}]`).click();
    await page.getByText('群目录读取完成，共 2 个授权群。目录预读没有启动消息同步。', { exact: true }).waitFor();
  }
  let groups = (await api('source-groups')).items;
  assert.equal(groups.length, 4);
  await page.goto(base + '#settings/groups', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-group-none]');
  await page.locator('[data-group-none]').click();
  await page.locator('[data-group-save]').click();
  await page.getByText('群聊范围已保存，后续导入和提取按所选群执行。').waitFor();
  await open();
  await sync();
  assert.deepEqual((await audit()).at(-1).allowed, []);
  assert.deepEqual((await audit()).at(-1).delivered, []);
  checks.push('Synthetic adapter catalog reaches the actual group page; saved empty scope reaches the reader as []');

  await page.goto(base + '#settings/groups', { waitUntil: 'networkidle' });
  groups = groups.filter(group => group.label === '合成通知群');
  for (const group of groups) await page.locator(`[data-group-id="${group.id}"]`).check();
  await page.locator('[data-group-save]').click();
  await page.getByText('群聊范围已保存，后续导入和提取按所选群执行。').waitFor();
  await open();
  for (const type of ['wechat', 'wecom']) await sync(type);
  const calls = await audit();
  assert.deepEqual(calls.at(-2).allowed, ['notice@chatroom']);
  assert.deepEqual(calls.at(-1).allowed, ['R:notice']);
  const sourceCount = async () => (await api('source-groups')).items.reduce((total, group) => total + group.message_count, 0);
  assert.equal(await sourceCount(), 2);
  await sync();
  assert.equal(await sourceCount(), 2);
  assert.equal((await api('items')).items.length, 0);
  assert.equal((await api('schedule')).items.length, 0);
  checks.push('Selected WeChat/WeCom folders reach the reader; repeated stable IDs deduplicate without schedules or items');

  const autoForm = page.locator('[data-auto-source=wechat]');
  await autoForm.locator('[name=automatic]').check();
  await autoForm.locator('[name=consent]').check();
  await autoForm.locator('button[type=submit]').click();
  await until(async () => (await records())[0].automatic, 'Automatic schedule was not saved');
  await page.locator('[data-auto-stop=wechat]').click();
  await until(async () => !(await records())[0].automatic, 'Automatic schedule was not paused');
  await refresh();
  checks.push('The actual page enables the automatic schedule after a successful synthetic read and persists an explicit pause');

  await open();
  const current = (await records())[0];
  await api('auto-sources/wechat', 'PUT', { config: current.config, automatic: false,
    interval_seconds: 600, revision: current.revision, consent: true });
  await page.locator('[data-auto-source=wechat] [name=consent]').check();
  await Promise.all([
    page.waitForResponse(response => response.request().method() === 'PUT' && response.status() === 409),
    page.locator('[data-auto-source=wechat] button[type=submit]').click(),
  ]);
  await page.getByText(/保存结果需核查/).waitFor();
  assert.equal((await records())[0].interval_seconds, 600);
  checks.push('An actual 409 on stale form revision reloads persisted settings without overwriting the concurrent edit');

  await writeFile(resolve(state, 'reader-mode'), 'blocked');
  await page.locator('[data-auto-sync=wechat]').click();
  await until(async () => (await api('sync/status?connection_id=wechat-auto')).status === 'running', 'No running job');
  await page.locator('[data-auto-stop=wechat]').click();
  await writeFile(resolve(state, 'reader-mode'), 'ready');
  await until(async () => (await api('sync/status?connection_id=wechat-auto')).status !== 'running', 'Stop did not settle');
  assert.equal((await api('sync/status?connection_id=wechat-auto')).error.code, 'SYNC_CANCELLED');
  await refresh();
  assert.equal((await records())[0].automatic, false);
  checks.push('Page pause sends the running job identity and actual worker cancellation persists');

  await writeFile(resolve(state, 'reader-mode'), 'blocked');
  await page.locator('[data-auto-sync=wechat]').click();
  await until(async () => (await api('sync/status?connection_id=wechat-auto')).status === 'running', 'No interrupted job');
  await stop();
  await writeFile(resolve(state, 'reader-mode'), 'ready');
  await start();
  assert.equal((await page.request.get(base + 'api/auto-sources')).status(), 401);
  await login();
  assert.equal((await records())[0].readiness, 'recovering');
  assert.equal((await api('sync/status?connection_id=wechat-auto')).error.code, 'SYNC_INTERRUPTED');
  assert.equal((await records())[0].group_scope.selected, 1);
  await sync();
  assert.equal((await api('sync/status?connection_id=wechat-auto')).status, 'succeeded');
  checks.push('Forced process restart expires the session, recovers the running DB job and preserves selected scope for explicit retry');

  await writeFile(resolve(state, 'reader-mode'), 'offline');
  await sync();
  assert.equal((await api('sync/status?connection_id=wechat-auto')).error.code, 'CLIENT_NOT_RUNNING');
  const count = (await audit()).length;
  await page.context().setOffline(true);
  await page.locator('[data-auto-reload]').click();
  await page.getByText(/当前状态待核查/).waitFor();
  assert.equal(await page.locator('[data-auto-sync=wechat]').isDisabled(), true);
  await page.context().setOffline(false);
  await writeFile(resolve(state, 'reader-mode'), 'ready');
  await refresh();
  assert.equal((await audit()).length, count);
  await sync();
  assert.equal((await api('sync/status?connection_id=wechat-auto')).status, 'succeeded');
  const features = (await api('capabilities')).features;
  assert.equal(features.wechat, 'not_implemented');
  assert.equal(features.wecom, 'not_implemented');
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  checks.push('Synthetic client failure and browser offline recover through GET then explicit retry; capabilities stay not_implemented');
  assert.equal(checks.length, 8);
  console.log(JSON.stringify({ passed: true, groups: checks.length, checks }, null, 2));
} finally {
  await browser.close();
  await stop();
  await mkdir(resolve(frontend, 'checks/artifacts'), { recursive: true });
  await writeFile(resolve(frontend, 'checks/artifacts/auto-sources-http-results.json'), JSON.stringify({
    passed: checks.length === 8, checks, state, backend,
    scope: 'Real loopback HTTP and process restart; synthetic reader/extractor/owner/temp DB. No client, account key, real WAL or network reconnect acceptance.',
  }, null, 2));
}
