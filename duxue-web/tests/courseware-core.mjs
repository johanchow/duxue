// Manual core journey against real Web/API/PostgreSQL/models. No API mocks or CI hook.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { createHash } from 'node:crypto';

const base = process.env.WEB_TEST_URL || 'http://127.0.0.1:3031';
const output = resolve(process.env.MATHSTAGE_OUT_DIR || '../duxue-server/var/qa/mathstage-core');
const timeout = Number(process.env.MATHSTAGE_GENERATION_TIMEOUT_MS || 600000);
await mkdir(output, { recursive: true });
const report = { started_at: new Date().toISOString(), base, features: {} };
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' });
const page = await browser.newPage({ locale: 'zh-CN', viewport: { width: 1440, height: 1000 } });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
const persist = (name, value) => writeFile(resolve(output, name), JSON.stringify(value, null, 2) + '\n', { mode: 0o600 });
const hash = text => createHash('sha256').update(text).digest('hex');
let coursewareId;
page.on('response', response => {
  const path = new URL(response.url()).pathname;
  const resource = /^\/api\/guardian\/courseware\/([0-9a-f-]{36})$/.exec(path);
  if (!coursewareId && resource && response.request().method() === 'GET' && response.ok()) {
    coursewareId = resource[1];
    report.courseware_id = coursewareId;
  }
});
async function readView() {
  const response = await page.request.get(base + '/api/guardian/courseware/' + coursewareId);
  assert(response.ok(), `courseware GET failed: ${response.status()}`);
  return response.json();
}
async function waitVersion(version) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (coursewareId) {
      const view = await readView();
      if (view.production_status?.stage === 'failed') {
        await persist('failure-view.json', view);
        throw new Error(`Production failed: ${view.production_status.error_code}`);
      }
      if (view.current_version?.version_no === version && !view.active_revision_pending) return view;
    }
    await new Promise(resolve => setTimeout(resolve, 1200));
  }
  throw new Error(`Timed out waiting for v${version}`);
}
async function waitFrame() {
  const frame = page.frameLocator('iframe.mathstage-frame');
  await frame.locator('body').waitFor({ timeout: 15000 });
  return frame;
}
try {
  assert(process.env.MATHSTAGE_LOGIN_FILE, 'MATHSTAGE_LOGIN_FILE must point to a private test-account login JSON');
  const login = JSON.parse(await readFile(process.env.MATHSTAGE_LOGIN_FILE, 'utf8'));
  const response = await page.request.post(base + '/api/auth/login', {
    headers: { Origin: base }, data: { email: login.email, code: login.code },
  });
  assert(response.ok(), `Test login failed: ${response.status()}`);
  await page.goto(base);
  await page.getByRole('button', { name: '＋ 新建对话' }).click();
  await page.getByText('今天准备教什么？').waitFor();
  await page.getByLabel('教学任务').fill('面向小学四年级，制作23×14的乘法竖式互动课件，分步演示拆位、进位与对齐，包含下一步、上一步、重播和交互探索。请保留清晰的一级主标题。');
  await page.getByRole('button', { name: '开始生成 ↗' }).click();
  const v1 = await waitVersion(1);
  assert(v1.current_version.html_document, 'real HTML was not delivered');
  assert(v1.current_version.fallback_screenshot, 'sandbox screenshot missing');
  await persist('v1.json', v1);
  const frame = await waitFrame();
  if (v1.current_version.verification_status === 'low_confidence') {
    await page.locator('.paper').getByText('待人工复核', { exact: true }).waitFor();
  }
  await frame.locator('h1').first().waitFor();
  const originalText = await frame.locator('body').innerText();
  await page.screenshot({ path: resolve(output, '01-created.png'), fullPage: true });
  const before = await page.locator('iframe.mathstage-frame').screenshot();
  await frame.getByRole('button', { name: /下一步/ }).first().click();
  await page.waitForTimeout(700);
  const after = await page.locator('iframe.mathstage-frame').screenshot();
  assert.notEqual(hash(before), hash(after), 'step interaction did not change the rendered stage');
  await page.screenshot({ path: resolve(output, '02-next-step.png'), fullPage: true });
  report.features['CW-01'] = { passed: true, version: 1, content_sha256: hash(v1.current_version.html_document), verification_status: v1.current_version.verification_status };
  console.log('CW-01 passed: real generation and stage interaction');

  // Reset transient playback before comparing presentation-only revision text.
  await frame.getByRole('button', { name: /重播|重新开始|重置/ }).first().click();
  await page.getByLabel('教学任务').fill('仅把课件一级主标题 h1 的文字颜色改为 #dc2626。不要修改任何文案、步骤、数值、其他配色和交互。');
  await page.getByRole('button', { name: '提交修订' }).click();
  const v2 = await waitVersion(2);
  await persist('v2.json', v2);
  await page.locator('.conversation').getByText(/已从 v1 修订至 v2/).waitFor();
  // The UI independently polls; wait until it has mounted the matching revision.
  await page.locator('iframe.mathstage-frame').waitFor();
  const revised = await waitFrame();
  const colorDeadline = Date.now() + 20000;
  while (Date.now() < colorDeadline) {
    const color = await revised.locator('h1').first().evaluate(el => getComputedStyle(el).color).catch(() => '');
    if (color === 'rgb(220, 38, 38)') break;
    await page.waitForTimeout(300);
  }
  assert.equal(await revised.locator('h1').first().evaluate(el => getComputedStyle(el).color), 'rgb(220, 38, 38)');
  assert.equal(await revised.locator('body').innerText(), originalText, 'presentation-only revision changed teaching text');
  await page.screenshot({ path: resolve(output, '03-revised.png'), fullPage: true });
  await page.getByLabel('更多产物操作').click();
  await page.getByRole('button', { name: '撤销', exact: true }).click();
  assert.equal((await waitVersion(1)).current_version.html_document, v1.current_version.html_document);
  await page.getByLabel('更多产物操作').click();
  await page.getByRole('button', { name: '重做', exact: true }).click();
  assert.equal((await waitVersion(2)).current_version.html_document, v2.current_version.html_document);
  report.features['CW-02'] = { passed: true, version: 2, content_sha256: hash(v2.current_version.html_document) };
  console.log('CW-02 passed: local revision, Undo and Redo');

  await page.getByLabel('更多产物操作').click();
  await page.getByRole('button', { name: '保存到资源库', exact: true }).click();
  await page.getByLabel('更多产物操作').click();
  await page.getByRole('button', { name: '已保存', exact: true }).waitFor();
  const saved = await readView();
  assert.equal(saved.retention_status, 'saved');
  await page.reload();
  await page.getByRole('button', { name: '资源库', exact: true }).click();
  await page.locator(`button[data-artifact-id="${coursewareId}"]`).click();
  const reopenedFrame = await waitFrame();
  assert.equal(await reopenedFrame.locator('h1').first().evaluate(el => getComputedStyle(el).color), 'rgb(220, 38, 38)');
  const reopened = await readView();
  assert.deepEqual(reopened.current_version, saved.current_version);
  await persist('reopened.json', reopened);
  await page.screenshot({ path: resolve(output, '04-reopened.png'), fullPage: true });
  report.features['CW-03'] = { passed: true, retention_status: reopened.retention_status, version: 2 };
  assert.deepEqual(errors, []);
  report.passed = true;
  console.log('CW-03 passed: saved resource survives browser reload and reopening');
} catch (error) {
  report.passed = false;
  report.error = error.stack;
  await page.screenshot({ path: resolve(output, 'failure.png'), fullPage: true }).catch(() => {});
  throw error;
} finally {
  report.finished_at = new Date().toISOString();
  report.browser_errors = errors;
  await persist('report.json', report);
  await browser.close();
}
