import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

// Start the untouched approved prototype separately, and compare at the same viewport.
const baseline = process.env.BAYMUSE_PREVIEW_URL || 'http://127.0.0.1:5189/';
const actual = process.env.BAYMUSE_APP_URL || 'http://127.0.0.1:5173/';
await mkdir('checks/artifacts/parity', { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const results = [];
try {
  for (const theme of ['dark', 'light']) {
    for (const route of ['home', 'today', 'inbox', 'calendar', 'muse', 'settings']) {
      const captures = [];
      for (const [name, url] of [['approved', baseline], ['app', actual]]) {
        const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
        await page.addInitScript(theme => localStorage.setItem('baymuse-product-theme-v2', theme), theme);
        await page.goto(`${url}#${route}`, { waitUntil: 'networkidle' });
        await page.evaluate(() => document.fonts.ready);
        await page.mouse.move(0, 0);
        await page.screenshot({ path: `checks/artifacts/parity/${route}-${theme}-${name}.png`, fullPage: true });
        captures.push(await page.locator('.site-header,.brand,.page-heading,.home-title,.reader,.detail-content,.calendar-layout,.muse-layout').evaluateAll(elements => elements.map(element => {
          const rect = element.getBoundingClientRect(), style = getComputedStyle(element);
          return { className: element.className, x: rect.x, y: rect.y, width: rect.width, height: rect.height, fontFamily: style.fontFamily, fontSize: style.fontSize, color: style.color, background: style.backgroundColor };
        })));
        await page.close();
      }
      assert.deepEqual(captures[1], captures[0], `${route}/${theme}: layout or typography differs from approved preview`);
      results.push({ route, theme, layoutAndTypography: 'identical' });
    }
  }
  await writeFile('checks/artifacts/visual-parity.json', JSON.stringify(results, null, 2));
  console.log(JSON.stringify({ result: 'passed', comparisons: results.length, checks: 'Approved DOM geometry, typography, colors; both themes, six routes', screenshots: 'checks/artifacts/parity/' }, null, 2));
} finally { await browser.close(); }
