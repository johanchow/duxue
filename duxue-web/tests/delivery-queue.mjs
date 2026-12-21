import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const browser = await chromium.launch({
  channel: process.env.CHROME_CHANNEL || 'chrome',
});
try {
  const page = await browser.newPage({ locale: 'zh-CN' });
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));
  const resources = ['甲', '乙', '丙'].map((title, i) => ({
    title,
    version: i + 2,
    artifact_type: 'interactive_courseware',
    artifact_id: '00000000-0000-4000-8000-00000000000' + (i + 1),
  }));
  const requests = [];
  const stage = {
    id: 'd'.repeat(64),
    html: '<button onclick="this.textContent=123">点击互动</button>',
  };
  let denied = false;
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.slice(5);
    const send = (json, status = 200) => route.fulfill({ json, status });
    if (path === 'session') return send({ authenticated: true });
    if (path === 'wards') return send([]);
    if (path === 'v1/conversations') return send({ items: [] });
    if (path === 'v1/artifacts') return send({ items: resources });
    if (path === 'v1/artifacts/delivery-order') {
      const { items } = route.request().postDataJSON();
      return send({ items: [items[1], items[0], items[2]] });
    }
    if (!path.endsWith('/delivery')) return send({}, 404);
    const [, , artifact_id, , v] = path.split('/');
    const {
      audience,
      mode,
      approved,
      reveal,
      stage: token,
    } = Object.fromEntries(url.searchParams);
    const item = resources.find((r) => r.artifact_id === artifact_id);
    requests.push({ audience, mode, approved, reveal, token, item });
    if (denied) return send({}, 403);
    assert.equal(Number(v), item.version);
    const doc = {
      artifact_id,
      version: item.version,
      audience,
      mode,
      policy: 'delivery-1',
      title: '学习材料',
      blocks: [],
      warnings: [],
      delivery_grade: 'ready',
      allowed_actions: [],
    };
    const id = String(item.version).repeat(24);
    if (mode === 'prepare') {
      const candidates = [{ kind: 'text', id, text: item.title + '仅复核' }];
      if (token === 'preview') return send({ ...doc, candidates: [], stage });
      return send({ ...doc, candidates, stage_available: item.title === '甲' });
    }
    if (token === stage.id) return send({ ...doc, stage });
    if (approved !== id) return send({}, 409);
    return send({
      ...doc,
      blocks: [
        { kind: 'text', text: item.title + (reveal ? '已展开' : '已批准') },
      ],
      allowed_actions: reveal ? [] : ['reveal_next'],
    });
  });
  const click = (name) =>
    page.getByRole('button', { name, exact: true }).click();
  await page.goto(process.env.WEB_TEST_URL || 'http://127.0.0.1:3031');
  await click('资源库');
  for (const item of resources)
    await page.getByLabel('选择「' + item.title + '」加入连讲队列').check();
  await click('AI 排序');
  await page.locator('.library-queue-title').first().getByText('乙').waitFor();
  await click('连续讲解 (3)');
  await page.getByLabel('乙仅复核').check();
  await click('下一份');
  await click('复核互动演示');
  await click('批准整份互动演示');
  const start = requests.length;
  await click('从头连讲');
  await click('展示下一步');
  await page.getByText('乙已展开').waitFor();
  await click('下一份');
  const frame = page.frameLocator('iframe.mathstage-frame');
  await frame.getByText('点击互动').click();
  await frame.getByText('123').waitFor();
  assert.equal(
    await page.locator('iframe.mathstage-frame').getAttribute('sandbox'),
    'allow-scripts',
  );
  await click('下一份');
  await page.getByText('本份内容尚未复核，请跳过。').waitFor();
  denied = true;
  await click('上一份');
  await page.locator('.delivery').getByRole('alert')
    .filter({ hasText: '无法验证交付权限或版本，请返回重试' }).waitFor();
  assert.equal(await page.locator('iframe,.delivery-review').count(), 0);
  denied = false;
  await click('上一份');
  await page.getByText('乙已展开').waitFor();
  assert.ok(
    requests
      .slice(start)
      .every(
        (r) =>
          r.audience === 'student' &&
          r.mode === 'present' &&
          r.item.title !== '丙',
      ),
  );
  assert.doesNotMatch(page.url(), /approved|stage=|reveal/);
  const last = requests.length;
  await page.reload();
  await page.getByRole('button', { name: '进入复核' }).waitFor();
  assert.equal(requests.length, last);
  await click('进入复核');
  assert.equal(await page.getByLabel('乙仅复核').isChecked(), false);
  assert.deepEqual(errors, []);
  console.log('Delivery queue browser regression passed');
} finally {
  await browser.close();
}
