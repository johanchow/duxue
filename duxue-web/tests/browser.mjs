// Deterministic UI regression against the local Next server, including renderer failure paths.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const url = process.env.WEB_TEST_URL || 'http://127.0.0.1:3031';
const browser = await chromium.launch({
  channel: process.env.CHROME_CHANNEL || 'chrome',
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const sampleRawHtml = `<!DOCTYPE html>
  <html lang="zh-CN"><head><meta charset="UTF-8"><style>body{font-family:sans-serif;padding:20px;min-height:620px;}</style></head>
  <body>
    <h1>乘法竖式互动舞台</h1>
    <p id="status">第 1 步：个位 4×23 = 92</p>
    <button id="next">下一步演示</button>
    <button id="crash">模拟运行异常</button>
    <button id="silence">停止心跳</button>
    <script>
      document.getElementById('next').addEventListener('click', () => {
        document.getElementById('status').textContent = '第 2 步：十位 10×23 = 230，合并 322';
      });
      document.getElementById('crash').addEventListener('click', () => {
        throw new Error('模拟脚本异常');
      });
      document.getElementById('silence').addEventListener('click', () => {
        const last = setInterval(() => {}, 1000);
        for (let i = 1; i <= last; i++) clearInterval(i);
      });
    </script>
  </body></html>`;
  // Use the actual server assembly, including CSP and Bridge, instead of impersonating it.
  const sampleHtml = execFileSync(
    process.env.MATHSTAGE_PYTHON || 'python3',
    ['-c', 'import sys; from app.infrastructure.media.html_sandbox import assemble_sandbox_html; print(assemble_sandbox_html(sys.stdin.read()))'],
    { cwd: fileURLToPath(new URL('../../duxue-server', import.meta.url)), input: sampleRawHtml, encoding: 'utf8' },
  );
  let noBridge = false;
  let delayedThreads = false;
  let authenticated = false;
  const id = 'acc0ccbc-80e4-44c0-9667-722ecb315370';
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.slice(5);
    const reply = (json, status = 200) => route.fulfill({ status, json });
    if (path === 'auth/sms-code/send') {
      assert.deepEqual(route.request().postDataJSON(), {phone: '13800138000'});
      return reply({}, 202);
    }
    if (path === 'auth/register' || path === 'auth/login') {
      assert.equal(route.request().postDataJSON()[path.endsWith('login') ? 'phone' : 'email'], path.endsWith('login') ? '13800138000' : 'teacher@example.test');
      authenticated = true;
      return reply({ authenticated });
    }
    if (path === 'session')
      return reply({ authenticated }, authenticated ? 200 : 401);
    if (!authenticated) return reply({}, 401);
    if (path === 'v1/conversations') {
      if (delayedThreads) {
        await new Promise(resolve => setTimeout(resolve, 700));
        return reply({items: [{thread_id: id, title: '最近对话'}]});
      }
      return reply({ items: [] });
    }
    if (path === 'v1/conversations/' + id + '/messages') return reply({items: []});
    if (path === 'wards') return reply([]);
    if (path === 'v1/artifacts')
      return reply({
        items: [
          {
            artifact_id: id,
            artifact_type: 'interactive_courseware',
            title: '立体几何',
          },
        ],
      });
    if (path === 'guardian/courseware/' + id)
      return reply({
        title: '乘法竖式',
        status: 'ready',
        state_revision: 1,
        current_version: {
          version_no: 1,
          verification_status: 'low_confidence',
          methodology_key: '拆位面积模型 + 进位动效',
          change_summary: '初版互动课件',
          rendered_html: noBridge ? '<h1>没有初始化桥接的课件</h1>' : sampleHtml,
          fallback_summary: '23 × 14 = 322 分步演示',
          steps: [],
        },
      });
    if (path === 'logout') {
      authenticated = false;
      return reply({});
    }
    throw new Error('Unexpected route ' + path);
  });
  await page.goto(url);
  await page.getByRole('heading', { name: '读学教学工作台' }).waitFor();
  assert(
    (await page.getByRole('link', { name: /下载读学 App/ }).count()) >= 2,
    'app download links missing',
  );
  await page.locator('.hero-photo').evaluate((img) => img.decode());
  assert.equal(await page.locator('.feature-strip .task-art').count(), 3);
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.getByRole('button', { name: '登录工作台' }).isVisible());
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole('tab', { name: '注册账号' }).click();
  await page.getByLabel('邮箱或手机号', { exact: true }).fill('teacher@example.test');
  await page.getByLabel('显示名称').fill('测试老师');
  await page.getByPlaceholder('6 位数字验证码').fill('123456');
  await page.getByRole('button', { name: '注册并进入工作台' }).click();
  await page.getByText('今天准备教什么？').waitFor();
  assert.equal(await page.getByText('综合创作').count(), 0);
  assert.equal(await page.getByLabel('关联学生上下文').count(), 0);
  assert(await page.getByRole('button', { name: '开始生成 ↗' }).isDisabled());
  await page.getByRole('button', { name: /备一节勾股定理讲义/ }).click();
  assert((await page.getByLabel('教学任务').inputValue()).includes('勾股定理'));
  assert(await page.getByRole('button', { name: '开始生成 ↗' }).isEnabled());
  await page.getByRole('button', { name: /▤资源库/ }).click();
  await page.getByRole('button', { name: /立体几何/ }).click();
  const frameEl = page.locator('iframe.mathstage-frame');
  await frameEl.waitFor();
  await page.getByText('待人工复核', {exact: true}).waitFor({timeout: 1500});
  assert.equal(await frameEl.getAttribute('sandbox'), 'allow-scripts');
  const frame = page.frameLocator('iframe.mathstage-frame');
  await frame.getByText('第 1 步：个位 4×23 = 92').waitFor();
  assert(await frame.locator('body').evaluate(() => {
    try { void window.parent.document.body; return false; } catch { return true; }
  }), 'sandbox must prevent access to the host document');
  await frame.getByRole('button', { name: '下一步演示' }).click();
  await frame.getByText('第 2 步：十位 10×23 = 230，合并 322').waitFor();
  // A message from the host window cannot impersonate the active sandbox.
  await page.evaluate(() => window.postMessage({type: 'mathstage:error', message: '伪造消息'}, '*'));
  assert.equal(await page.locator('.mathstage-fallback').count(), 0);
  // Verify MathStageBridge error fallback and recovery
  await frame.getByRole('button', { name: '模拟运行异常' }).click();
  await page.locator('.mathstage-fallback').getByText(/模拟脚本异常/).waitFor();
  await page.getByRole('button', { name: '重新加载互动舞台' }).click();
  await frameEl.waitFor();
  await frame.getByRole('button', { name: '停止心跳' }).click();
  await page.locator('.mathstage-fallback').getByText(/互动舞台失去响应/).waitFor({ timeout: 11000 });
  await page.getByRole('button', { name: '重新加载互动舞台' }).click();
  await frame.getByRole('button', { name: '下一步演示' }).click();
  await frame.getByText('第 2 步：十位 10×23 = 230，合并 322').waitFor();
  await page.getByRole('button', { name: '全屏授课' }).click();
  await page.getByRole('button', { name: '退出授课' }).click();
  await page.emulateMedia({ media: 'print' });
  assert(await page.locator('.printonly article').last().isVisible());
  await page.emulateMedia({ media: 'screen' });
  noBridge = true;
  await page.getByRole('button', { name: '关闭资源' }).click();
  await page.getByRole('button', { name: /立体几何/ }).click();
  await page.locator('.mathstage-fallback').getByText(/互动舞台启动超时/).waitFor({ timeout: 14000 });
  noBridge = false;
  await page.getByRole('button', { name: '重新加载互动舞台' }).click();
  // Reloading reuses the loaded version, so reopening fetches the healthy test response.
  await page.getByRole('button', { name: '关闭资源' }).click();
  await page.getByRole('button', { name: /立体几何/ }).click();
  await page.frameLocator('iframe.mathstage-frame').getByRole('button', {name: '下一步演示'}).waitFor();
  delayedThreads = true;
  await page.reload();
  await page.getByRole('button', { name: /▤资源库/ }).click();
  await page.getByRole('heading', {name: '我的资源库'}).waitFor();
  await page.waitForTimeout(1000);
  assert(await page.getByRole('heading', {name: '我的资源库'}).isVisible(), 'late conversation restore must not override resource navigation');
  await page.setViewportSize({ width: 390, height: 844 });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    'mobile overflow',
  );
  await page.getByRole('button', { name: '退出登录' }).click();
  await page.getByRole('button', { name: '登录工作台' }).waitFor();
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    'mobile landing overflow',
  );
  await page.getByLabel('邮箱或手机号', {exact: true}).fill('13800138000');
  await page.getByRole('button', {name:'获取验证码'}).click();
  await page.getByText('验证码已发送，10 分钟内有效。').waitFor();
  await page.getByPlaceholder('6 位数字验证码').fill('123456');
  await page.getByRole('button', {name:'登录工作台'}).click();
  await page.getByText('今天准备教什么？').waitFor();
  assert.deepEqual(errors.filter(e => e !== '模拟脚本异常'), []);
  console.log(
    '通过：身份入口、资源重开、真实 CSP/Bridge、步骤交互、消息来源隔离、异常降级、启动超时、投屏、打印和手机布局。',
  );
} finally {
  await browser.close();
}
