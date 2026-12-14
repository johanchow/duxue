import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const url = process.env.WEB_TEST_URL || 'http://127.0.0.1:3031';
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' });
try {
  const page = await browser.newPage({ locale: 'zh-CN', viewport: { width: 390, height: 844 } });
  let failScript = true;
  let sends = 0;
  await page.route('https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js', route => {
    if (failScript) return route.abort();
    return route.fulfill({ contentType: 'application/javascript', body: `
      window.initAliyunCaptcha = options => {
        window.failCaptcha = options.onError;
        document.querySelector(options.button).addEventListener('click', () => {
          window.finishCaptcha = () => options.success('verified-proof');
        });
        options.getInstance({});
      };
    ` });
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/session') return route.fulfill({ status: 401, json: {} });
    if (path === '/api/auth/email-code/send') {
      sends++;
      assert.deepEqual(route.request().postDataJSON(), {
        email: 'teacher@example.test', captcha_scene: 'web', captcha_token: 'verified-proof',
      });
      if (sends === 1) return route.fulfill({ status: 403, json: { detail: '人机验证未通过，请重新验证' } });
      return route.fulfill({ status: 202, json: {} });
    }
    throw new Error(`Unexpected API call: ${path}`);
  });
  await page.goto(url);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  const dialog = page.getByRole('dialog');
  const account = dialog.getByLabel('邮箱或手机号', { exact: true });
  await account.fill('teacher@example.test');
  await dialog.getByRole('button', { name: '重试人机验证' }).waitFor();
  assert.equal(await dialog.locator('.row button').count(), 1,
    'CAPTCHA failure should leave one retry action in the code row');
  assert.equal(sends, 0, 'a failed CAPTCHA script must not send a code');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));

  failScript = false;
  await dialog.getByRole('button', { name: '重试人机验证' }).click();
  await dialog.getByRole('button', { name: '获取验证码' }).click();
  assert.equal(sends, 0, 'starting CAPTCHA must not send before verification succeeds');
  await page.evaluate(() => { window.failCaptcha(); window.finishCaptcha(); });
  await dialog.getByRole('button', { name: '重试人机验证' }).waitFor();
  assert.equal(sends, 0, 'an invalidated CAPTCHA instance must not send from a stale callback');
  await dialog.getByRole('button', { name: '重试人机验证' }).click();
  await dialog.getByRole('button', { name: '获取验证码' }).click();
  await page.evaluate(() => window.finishCaptcha());
  await dialog.getByRole('alert').filter({ hasText: '人机验证未通过' }).waitFor();
  assert(await dialog.getByRole('button', { name: '获取验证码' }).isEnabled(),
    'a rejected proof must allow a new challenge without entering cooldown');
  await dialog.getByRole('button', { name: '获取验证码' }).click();
  await page.evaluate(() => window.finishCaptcha());
  await dialog.getByRole('status').filter({ hasText: '验证码已发送至你的邮箱' }).waitFor();
  assert.equal(sends, 2);
  assert(await dialog.getByRole('button', { name: /秒后重发/ }).isDisabled());

  await dialog.getByPlaceholder('6 位数字验证码').fill('123456');
  await dialog.getByRole('button', { name: '没有账号？去注册' }).click();
  assert.equal(await dialog.getByPlaceholder('6 位数字验证码').inputValue(), '123456');
  assert.equal(await account.inputValue(), 'teacher@example.test');
  await dialog.getByLabel('显示名称').fill('林老师');
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}px overflow`);
    const box = await dialog.boundingBox();
    assert(box.x >= 0 && box.x + box.width <= width, `${width}px dialog bounds`);
    assert(await dialog.getByRole('button', { name: '注册并进入工作台' }).isVisible());
  }
  await page.setViewportSize({ width: 320, height: 568 });
  const submit = dialog.getByRole('button', { name: '注册并进入工作台' });
  await submit.scrollIntoViewIfNeeded();
  const submitBox = await submit.boundingBox();
  assert(submitBox.y >= 0 && submitBox.y + submitBox.height <= 568,
    'the form must scroll to the submit action on a short mobile screen');
  await page.keyboard.press('Escape');
  assert.equal(await dialog.count(), 0);
  console.log('Auth regression passed: CAPTCHA failure/retry, verification gate/rejection, cooldown, account reuse and mobile layout.');
} finally {
  await browser.close();
}
