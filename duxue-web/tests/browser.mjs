// Deterministic UI regression against the local Next server, including renderer failure paths.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
const url = process.env.WEB_TEST_URL || 'http://127.0.0.1:3031';
const browser = await chromium.launch({
  channel: process.env.CHROME_CHANNEL || 'chrome',
});
try {
  const page = await browser.newPage({
    locale: 'zh-CN',
    viewport: { width: 1440, height: 900 },
  });
  const sample = JSON.parse(readFileSync(new URL('../../contracts/render/delivery-example.json', import.meta.url)));
  const { block_samples: refs } = JSON.parse(readFileSync(new URL('../../contracts/render/contract.json', import.meta.url)));
  const errors = [];
  let extraMaterialRequests = 0;
  let taskConfirmed = false;
  let pagingMaterials = false;
  page.on('pageerror', (error) => errors.push(error.message));
  const sampleRawHtml = `<!DOCTYPE html>
  <html lang="zh-CN"><head><meta charset="UTF-8"><style>body{font-family:sans-serif;padding:20px;min-height:620px;}</style></head>
  <body>
    <h1>乘法竖式互动舞台</h1>
    <input type="range" data-dx-param="speed" min="0" max="10" value="5">
    <span data-dx-output="product">92</span>
    <p id="status">第 1 步：个位 4×23 = 92</p>
    <button id="next" disabled>下一步演示</button>
    <button id="ask">💬 追问老师</button>
    <button id="add-question">追加问题</button>
    <button id="crash">模拟运行异常</button>
    <button id="silence">停止心跳</button>
    <script>
      const next = document.getElementById('next');
      next.addEventListener('click', () => {
        document.getElementById('status').textContent = '第 2 步：十位 10×23 = 230，合并 322';
      });
      next.disabled = false;
      document.getElementById('ask').addEventListener('click', () => {
        window.MathStageBridge.ask('为什么十位部分积要向左移一位？');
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
  const reportId = 'acc0ccbc-80e4-44c0-9667-722ecb315371';
  const deliveryStage = { id: 'd'.repeat(64), html: sampleHtml };
  let workbench = false;
  let deliveryDenied = false;
  let mediaRequests = 0;
  let version = 1;
  let messageItems = [];
  let commands = 0;
  let revisionPending = false;
  let sentMedia = false;
  let reportUnavailable = true;
  const courseware = { artifact_id: id, artifact_type: 'interactive_courseware', title: '乘法竖式' };
  const report = { artifact_id: reportId, artifact_type: 'grading_report', title: '两页批改', version: 1 };
  const creativeId = 'acc0ccbc-80e4-44c0-9667-722ecb315372';
  const creative = { artifact_id: creativeId, artifact_type: 'creative_work', title: '四季儿歌', version: 1 };
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABDQottAAAAABJRU5ErkJggg==', 'base64');
  const audioPath = `/api/v1/artifacts/${reportId}/audio/${id}`;
  const audioUrl = audioPath + '?version=1';
  const mp3 = readFileSync(new URL('../../duxue-app/assets/support/offer_help.mp3', import.meta.url));
  function historyTurn(user, artifacts, reply, attachment_keys = []) {
    messageItems.push(
      { role: 'user', message_id: id, content: user, attachment_keys },
      { role: 'assistant', message_id: id, content: reply, artifacts, courseware_id: artifacts.find(r => r.artifact_type === 'interactive_courseware')?.artifact_id },
    );
  }
  await page.route('https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js', (route) => route.fulfill({
    contentType: 'application/javascript',
    body: `window.initAliyunCaptcha = (options) => {
      document.querySelector(options.button).addEventListener('click', () => {
        options.success('test-captcha-proof');
      });
      options.getInstance({});
    };`,
  }));
  await page.addInitScript(() => {
    window.DuxueCaptcha = { postMessage: (token) => { window.captchaProof = token; } };
  });
  await page.goto(new URL('/auth-captcha', url).href);
  await page.locator('.captcha-brand .brand-logo img').evaluate(image => image.decode());
  await page.getByRole('button', { name: '开始验证' }).click();
  assert.equal(await page.evaluate(() => window.captchaProof), 'test-captcha-proof');
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.slice(5);
    if (path.includes('/audio/') || path.includes('/images/')) mediaRequests++;
    const reply = (json, status = 200) => route.fulfill({ status, json });
    if (path === 'v1/conversations/' + id + '/messages/' + id + '/report-error') {
      assert.equal(route.request().method(), 'POST');
      return reply({ reported: true });
    }
    if (path === 'auth/email-code/send') {
      assert.deepEqual(route.request().postDataJSON(), {email: 'teacher@example.test', captcha_scene: 'web', captcha_token: 'test-captcha-proof'});
      return reply({}, 202);
    }
    if (path === 'auth/sms-code/send') {
      assert.deepEqual(route.request().postDataJSON(), {phone: '13800138000', captcha_scene: 'web', captcha_token: 'test-captcha-proof'});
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
    if (path === 'v1/tasks/preview') {
      return reply({original:'整理时评并发群', command_id:id, proposal:'approval',
        content:'请确认任务安排', accepted:['整理时评'], excluded:[{goal:'发群',reason:'没有发送能力'}]});
    }
    if (path === 'v1/tasks') {
      if (route.request().method() === 'POST') {
        assert.deepEqual(route.request().postDataJSON(), {command_id:id, proposal:'approval'});
        taskConfirmed = true;
        return reply({id});
      }
      return reply({tasks:[],runs:taskConfirmed?[{id,status:'queued',plan:{instruction:'整理时评'},created_at:'2026-12-30T01:00:00Z',result:{}}]:[]});
    }
    if (path === 'v1/agent/turns' && route.request().postDataJSON()?.skill_hint === 'edu.live_talk') {
      const body = route.request().postDataJSON();
      assert.equal(body.content, '我们模拟辩论');
      assert.equal(body.review, true);
      assert.equal(body.minutes, 15);
      return reply({session_id:id, revision:0, voice_available:true,status:'clarify',preview:'你希望我扮演哪一方？'});
    }
    if (path.endsWith('/live-talk/reports')) {
      return reply([{session_id:id,title:'对谈复盘 · 面试',feedback:'追问时给出了实例',saved:false}]);
    }
    if (path.endsWith('/live-talk/'+id+'/report/save')) {
      assert.equal(route.request().method(),'POST');
      return reply({saved:true});
    }
    if (path.endsWith('/live-talk/'+id+'/answers')) {
      assert.deepEqual(route.request().postDataJSON(), {revision:0,answer:'反方'});
      return reply({session_id:id, revision:1, voice_available:true, status:'ready', preview:'我会扮演反方，围绕你的论据追问。'});
    }

    if (path.endsWith('/delivery')) {
      if (deliveryDenied) return reply({},403);
      const [, , artifact_id, , v] = path.split('/');
      const {audience,mode,approved,reveal,stage} = Object.fromEntries(new URL(route.request().url()).searchParams);
      const candidates = sample.blocks[0].text.split('\n\n').map((text,i) => ({kind:'text',text,id:String(i).repeat(24)}));
      const common = {artifact_id,version:Number(v),audience,mode,policy:'delivery-1',warnings:[],
        delivery_grade:'static',title:'学习材料',allowed_actions:[],blocks:[]};
      if (artifact_id === id && mode === 'prepare' && stage === 'preview') {
        assert.equal(audience, 'teacher');
        return reply({...common, delivery_grade:'ready', candidates:[], stage:deliveryStage});
      }
      if (artifact_id === id && mode === 'present') {
        assert.equal(audience, 'student');
        assert.equal(stage, deliveryStage.id);
        return reply({...common, delivery_grade:'ready', stage:deliveryStage});
      }
      if (mode === 'prepare') return reply({...common,candidates,blocks:candidates});
      assert.equal(approved,'0'.repeat(24));
      return reply({...common,blocks:[{kind:'text',text:'PublicInterview'},...(reveal ? [{kind:'text',text:'PublicStep'}] : [])],
        allowed_actions:mode === 'print' ? ['export_pdf'] : reveal ? [] : ['reveal_next']});
    }
    if (workbench && path === 'v1/agent/materials/' + id) {
      const version = Number(new URL(route.request().url()).searchParams.get('version') || 3);
      const ref = {ref_type:'artifact', ref_id:id, version};
      return reply({ title:'立体几何', ref, versions:[1,2,3], version,
        parts:[{index:0, ref:{...ref, anchor_id:'s1'}, preview:'观察截面 v' + version}], images:[] });
    }
    if (workbench && path === 'v1/agent/materials/' + reportId) {
      const ref = {ref_type:'artifact', ref_id:reportId, version:1};
      return reply({ title:report.title, ref, versions:[1], version:1,
        parts:[{index:1, ref:{...ref, anchor_id:'block-2'}, preview:'第二题题干'}],
        images:[{page:2, ref:{ref_type:'attachment', ref_id:reportId, version:'a'.repeat(64), anchor_id:'page-2'}}] });
    }
    if (workbench && path === 'materials') return reply({ key: 'material-page' });
    if (workbench && '/api/' + path === audioPath) {
      const download = new URL(route.request().url()).searchParams.has('download');
      return route.fulfill({
        contentType: 'audio/mpeg',
        headers: download ? { 'Content-Disposition': 'attachment; filename="reading.mp3"' } : {},
        body: mp3,
      });
    }
    if (workbench && path.includes('/images/')) return route.fulfill({ contentType: 'image/png', body: png });
    if (workbench && path === 'v1/agent/turns') {
      const body = route.request().postDataJSON();
      assert.equal(body.thread_id, id);
      if (body.content === '现在的速度呢') {
        assert.deepEqual(body.stage_observation, {thread_id:id,artifact_id:id,version:1,parameters:{speed:0},observations:{product:92}});
        historyTurn(body.content, [], '画面读数为零');
        return route.fulfill({contentType:'text/event-stream',body:`data: ${JSON.stringify({type:'result',value:{content:'画面读数为零'}})}\n\n`});
      }
      assert.equal(body.stage_observation, undefined);
      if (body.content === '创作一首四季儿歌') {
        historyTurn(body.content, [creative], '四季儿歌已就绪');
        return route.fulfill({ contentType: 'text/event-stream', body: `data: ${JSON.stringify({ type: 'result', value: creative })}\n\n` });
      }
      if (body.requested_artifacts?.[0] === 'interactive_courseware') {
        assert(!body.content.includes('第二题题干'));
        assert.deepEqual(body.material_refs.map(r => r.anchor_id), ['block-2', 'page-2']);
        assert.equal(body.material_refs[0].version, 1);
        assert.equal(body.attachment_keys.length, 0);
        historyTurn(body.content, [{ ...courseware, version: 1 }], '互动课件已就绪');
      } else if (body.content === '保留此草稿') {
        assert.deepEqual(body.material_refs, [{ref_type:'artifact', ref_id:id, version:2, anchor_id:'s1'}]);
        assert.equal(body.active_artifact, undefined);
        assert.equal(body.attachment_keys.length, 0);
        historyTurn(body.content, [], '普通对话已回复');
        return route.fulfill({
          contentType: 'text/event-stream',
          body: `data: ${JSON.stringify({ type: 'result', value: { content: '普通对话已回复' } })}

`,
        });
      } else {
        assert.equal(body.attachment_keys.length, 2);
        await new Promise(resolve => setTimeout(resolve, 500));
        for (let previous = 0; previous < 8; previous++)
          historyTurn('先检查材料 ' + previous, [], '准备好了。');
        historyTurn(body.content, [report], '已批改 2 题', body.attachment_keys);
        messageItems.at(-1).media = [{ kind: 'audio', url: audioUrl, title: '朗读示例', mime_type: 'audio/mpeg' }];
      }
      const result = body.requested_artifacts ? { courseware_id: id } : report;
      return route.fulfill({ contentType: 'text/event-stream', body: `data: ${JSON.stringify({ type: 'result', value: result })}

` });
    }
    if (workbench && path === 'v1/artifacts/' + creativeId) {
      return reply({ ...creative, active_version: 1, state_revision: 1, blocks: [{ kind: 'markdown', text: '春夏秋冬' }] });
    }
    if (workbench && path === 'v1/artifacts/' + reportId + '/media-events') {
      sentMedia = true;
      return route.fulfill({contentType:'text/event-stream', body:'data: invalid\n\ndata: null\n\ndata: {"status":"ready"}\n\n'});
    }
    if (workbench && path === 'v1/artifacts/' + reportId && reportUnavailable)
      return reply({detail:'暂时无法读取测试报告'}, 503);
    if (workbench && path === 'v1/artifacts/' + reportId) return reply({
      media_status: sentMedia ? 'ready' : 'queued',
      ...report, material_refs:[{ref_type:'artifact',ref_id:id,version:2,anchor_id:'removed'}], page_count: 2, active_version: 1, state_revision: 1, verification_status: 'verified',
      blocks: [
        { kind: 'grading_item', page: 1, label: '第 1 题', status: 'correct', reference_answers: {}, stem: '第一题题干' },
        { kind: 'grading_item', page: 2, label: '第 2 题', status: 'incorrect', stem: '第二题题干', student_answer:'PrivateStudent', explanation:'PrivateExplanation', reference_answers:{main:'PrivateKey'} },
        { kind: 'image_asset', data_url: 'data:image/png;base64,' + png.toString('base64'), caption: '红笔批注图' },
        { kind: 'diagram', title: '无源结构图' },
        { kind: 'audio_asset', data_url: audioUrl, title: '朗读示例', caption: '节奏跟读' },
        refs.stage, refs.missing_stage,
        { kind: 'photo', source_url: 'javascript:void(0)', source_title: '无效来源', data_url: 'data:image/png;base64,AAAA', caption: '损坏照片' },
        { kind: 'photo', source_url: 'https://example.org/picture' },
        sample.blocks[1],
        { kind: 'future_block' },
        { kind: 'markdown', text: '|元素|式子|\n|---|---|\n|水|$\\ce{H2O}$|\n\n' + '教学补充内容。'.repeat(500) },
      ],
    });
    if (workbench && path === 'guardian/courseware/' + id + '/revisions') {
      const body = route.request().postDataJSON();
      assert.equal(body.conversation_id, id);
      assert.equal(body.base_version_no, version);
      assert.equal(body.instruction, '放慢动画');
      commands++;
      revisionPending = true;
      historyTurn(body.instruction, [{ ...courseware, version, delivery_status: 'revising' }], '正在修订 v1。');
      setTimeout(() => {
        version = 2;
        revisionPending = false;
        messageItems.at(-1).artifacts = [{ ...courseware, version, delivery_status: 'ready' }];
        messageItems.at(-1).content = '已从 v1 修订至 v2。放慢动画节奏';
      }, 1000);
      return reply({ courseware_id: id }, 202);
    }
    if (path === 'v1/conversations') {
      if (workbench) {
        if (route.request().method() === 'POST') return reply({ thread_id: id, title: '两页批改对话' });
        return reply({ items: messageItems.length ? [{ thread_id: id, title: '两页批改对话' }] : [] });
      }
      if (delayedThreads) {
        await new Promise(resolve => setTimeout(resolve, 700));
        return reply({items: [{thread_id: id, title: '最近对话'}]});
      }
      return reply({ items: [] });
    }
    if (path === 'v1/conversations/' + id + '/messages')
      return reply({ items: workbench ? messageItems : [], title: '两页批改对话' });
    if (path === 'wards') return reply([]);
    if (path === 'v1/artifacts' && new URL(route.request().url()).searchParams.get('cursor') === 'next material') {
      extraMaterialRequests++;
      return reply({items:[{artifact_id:reportId, title:'第二页材料'}]});
    }
    if (path === 'v1/artifacts')
      return reply({
        next_cursor: pagingMaterials ? 'next material' : undefined,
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
        state_revision: version,
        active_version: version,
        active_revision_pending: revisionPending,
        history_controls: { version_summaries: Array.from({ length: version }, (_, i) => ({ version_no: i + 1 })) },
        current_version: {
          version_no: Number(new URL(route.request().url()).searchParams.get('version') || version),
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
  await page.locator('.season-hero h1').waitFor();
  assert.equal(await page.locator('.season-hero h1').textContent(), '小学至高中教育场景的通用AI智能体');
  assert.equal(await page.title(), '知芽 · K–12 AI 伴学答疑、智能备课与批改');
  await page.getByRole('link', { name: '知芽首页', exact: true }).locator('img').evaluate(image => image.decode());
  const brandColor = 'rgb(84, 85, 214)';

  assert.equal(await page.locator('.season-copy p').textContent(), '让孩子更独立地学、让老师更高效地教、让家长更放心地放手');
  assert(await page.locator('.sunrise').evaluate(canvas => {
    const scene = canvas.getBoundingClientRect();
    const hero = canvas.parentElement.getBoundingClientRect();
    return scene.left === hero.left && scene.right === hero.right;
  }), 'mountain scenery should span the entire hero');
  assert(await page.locator('.season-hero h1 em').evaluate(el => el.offsetHeight < 1.5 * parseFloat(getComputedStyle(el).fontSize)));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  assert.equal(await page.locator('.season-hero').evaluate(el => getComputedStyle(el, '::before').animationName), 'none');
  assert.equal(await page.locator('.glass-switch').count(), 0);
  assert.notEqual(await page.locator('.showcase-header').evaluate(el => getComputedStyle(el).backdropFilter), 'none');
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  assert.equal(await page.locator('[data-glass-host]').count(), 3);
  if (await page.evaluate(() => !!document.createElement('canvas').getContext('webgl2'))) {
    await page.waitForFunction(() => document.querySelectorAll('[data-glass-ready] canvas').length === 3);
    const lens = page.locator('.hero-ctas a').last().locator('canvas');
    assert(await lens.evaluate(c => c.width > 0 && c.height > 0));
  }
  // The sun settles after 2.4s. Moving the pointer must not shift any ridge.
  await page.waitForTimeout(2550);
  const pixels = selector => page.locator(selector).evaluate(c => c.toDataURL());
  const landscape = await pixels('.sunrise');
  const flock = await pixels('.sunrise-flock');
  await page.mouse.move(1280, 365);
  await page.waitForTimeout(350);
  assert.equal((await pixels('.sunrise')) === landscape, true, 'landscape shifted after sunrise');
  assert.notEqual((await pixels('.sunrise-flock')) === flock, true, 'birds stopped after sunrise');
  const favicon = await page.locator('link[rel="icon"]').getAttribute('href');
  const iconResponse = await page.request.get(new URL(favicon, url).href);
  assert.equal(iconResponse.status(), 200);
  assert((iconResponse.headers()['content-type'] || '').startsWith('image/'));

  assert(
    (await page.getByRole('link', { name: /下载知芽 App/ }).count()) >= 1,
    'app download links missing',
  );
  assert.deepEqual(await page.locator('main section[id]').evaluateAll(nodes => nodes.slice(0,4).map(n => n.id)),
    ['top', 'explore', 'workflow', 'family']);
  assert.equal(await page.locator('.showcase-content').evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(249, 248, 245)');
  await page.locator('.hero-ctas a').first().click();
  const transcript = page.locator('.transcript');
  assert.match(await transcript.innerText(), /地球绕太阳的轨道/);
  await transcript.locator('summary').click();
  assert.match(await transcript.innerText(), /地轴与轨道面/);
  await page.getByRole('button', { name:'换个角度' }).click();
  assert.equal(await transcript.locator('details').evaluate(el => el.open), false);
  assert.match(await transcript.innerText(), /南半球夏天/);
  await page.getByRole('button', { name:'动手验证' }).click();
  assert.match(await transcript.innerText(), /用手电筒垂直照桌面/);
  assert.equal(await page.locator('.lesson-modal iframe').count(), 0);
  const openSeasons = page.getByRole('button', { name: '打开 3D 四季实验' });
  const seasons = page.frameLocator('#explore .lesson-modal iframe');
  await openSeasons.click();
  await seasons.locator('canvas').first().waitFor();
  assert.equal(await page.locator('#explore iframe').getAttribute('sandbox'), 'allow-scripts');
  await seasons.getByRole('button', { name: '冬至' }).click();
  assert.equal(await seasons.locator('#sPhase').inputValue(), '180');
  await seasons.getByRole('button', { name: /地轴不倾斜/ }).click();
  assert.equal(await seasons.locator('#sTilt').inputValue(), '0');
  await seasons.getByText('50.0°', { exact: true }).nth(1).waitFor();
  assert.equal(await seasons.getByText('50.0°', { exact: true }).count(), 2);
  await page.locator('#explore .lesson-modal button').focus();
  await page.keyboard.press('Escape');
  await page.locator('#explore iframe').waitFor({ state: 'detached' });
  await page.locator('.preview-lesson').click();
  const originalLesson = page.frameLocator('.lesson-modal iframe');
  await originalLesson.locator('#canvas3d canvas').waitFor({timeout:10000});
  assert.equal(await page.locator('.lesson-modal iframe').getAttribute('sandbox'), 'allow-scripts');
  await originalLesson.locator('#btnNext').click();
  assert.match(await originalLesson.locator('#stepInd').innerText(), /1 \/ 14/);
  await originalLesson.locator('#btnPlay').click();
  await originalLesson.locator('#stepInd').filter({hasText:'2 / 14'}).waitFor({timeout:9000});
  await originalLesson.locator('#btnPlay').click();
  await originalLesson.locator('#btnReplay').click();
  assert.match(await originalLesson.locator('#stepInd').innerText(), /0 \/ 14/);
  await page.locator('.lesson-modal[open] button').click();
  await page.locator('.lesson-modal iframe').waitFor({state:'detached'});
  await page.locator('.report-example img').evaluate(img => img.decode());
  await page.setViewportSize({ width: 390, height: 844 });
  await openSeasons.click();
  await seasons.locator('canvas').first().waitFor();
  assert.equal(await seasons.locator('#sTilt').inputValue(), '23.5');
  assert(await seasons.locator('body').evaluate(el => el.scrollWidth <= el.clientWidth));
  await page.locator('#explore .lesson-modal button').click();
  await page.locator('#explore iframe').waitFor({ state: 'detached' });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.setViewportSize({ width: 1440, height: 900 });

  await page.locator('.prompt-options summary').click();
  await page.getByRole('button', { name: '数学 · 二次函数图像', exact: true }).click();
  await page.getByText('“帮我制作一个可调节参数的二次函数课件，观察图像的开口、顶点和对称轴”', { exact: true }).waitFor();
  await page.getByRole('button', { name: '数学 · 二次函数图像', exact: true }).evaluate(e => {
    if (e.getAttribute('aria-pressed') !== 'true') throw new Error('Prompt selection did not update');
  });
  assert.equal(await page.getByLabel('邮箱或手机号', { exact: true }).count(), 0);
  await page.getByRole('button', { name: '立即试做此课件' }).click();
  await page.getByRole('dialog').getByRole('heading', { name: '创建知芽账号' }).waitFor();
  await page.getByRole('dialog').locator('.brand-logo img').evaluate(image => image.decode());

  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '注册', exact: true }).click();
  await page.getByRole('dialog').getByRole('heading', { name: '创建知芽账号' }).waitFor();
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('dialog').count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.getByRole('button', { name: '登录', exact: true }).isVisible());
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.getByRole('dialog').waitFor();
  await page.getByRole('dialog').getByRole('button', { name: '没有账号？去注册' }).focus();
  await page.keyboard.press('Tab');
  assert.equal(await page.getByRole('button', { name: '关闭登录注册' }).evaluate(e => e === document.activeElement), true);
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  assert.equal(await page.getByRole('tablist', { name: '账号入口' }).count(), 0);
  const accountInput = page.getByLabel('邮箱或手机号', { exact: true });
  const codeInput = page.getByPlaceholder('6 位数字验证码');
  const getCode = page.getByRole('button', { name: '获取验证码' });
  await accountInput.fill('teacher@example.test');
  await getCode.click();
  await page.getByText('验证码已发送至你的邮箱，10 分钟内有效。').waitFor();
  await codeInput.fill('123456');
  await page.getByRole('button', { name: '没有账号？去注册' }).click();
  assert.equal(await codeInput.inputValue(), '123456');
  assert.equal(await accountInput.inputValue(), 'teacher@example.test');
  await page.getByRole('button', { name: '已有账号？去登录' }).click();
  await page.getByRole('button', { name: '登录工作台' }).waitFor();
  await page.getByRole('button', { name: '没有账号？去注册' }).click();
  await page.getByLabel('显示名称').fill('测试老师');
  await page.getByRole('button', { name: '注册并进入工作台' }).click();
  await page.getByText('今天准备教什么？').waitFor();
  await page.getByRole('button', {name:'任务', exact:true}).click();
  const tasks = page.getByRole('dialog', {name:'任务', exact:true});
  await tasks.getByLabel('任务要求').fill('整理时评并发群');
  await tasks.getByRole('button', {name:'预览任务'}).click();
  await tasks.getByText(/没有发送能力/).waitFor();
  assert.equal(taskConfirmed, false);
  await tasks.getByRole('button', {name:'确认执行以上可用事项'}).click();
  await tasks.getByText(/排队中/).waitFor();
  await tasks.getByRole('button', {name:'关闭'}).click();
  assert.equal(await page.locator('.starter-icon').count(), 4);
  assert.equal(await page.locator('.starter-icon').first().evaluate(el => getComputedStyle(el).stroke), brandColor);
  await page.locator('.brand[title="知芽 · 教师与家长工作台"] img').evaluate(image => image.decode());

  assert.equal(await page.getByLabel('教学任务').inputValue(), '帮我制作一个可调节参数的二次函数课件，观察图像的开口、顶点和对称轴');
  assert.equal(await page.getByText('综合创作').count(), 0);
  assert.equal(await page.getByLabel('关联学生上下文').count(), 0);
  assert(await page.getByRole('button', { name: '开始生成 ↗' }).isEnabled());
  await page.getByLabel('教学任务').clear();
  assert(await page.getByRole('button', { name: '开始生成 ↗' }).isDisabled());
  await page.getByRole('button', { name: /备一节勾股定理讲义/ }).click();
  assert((await page.getByLabel('教学任务').inputValue()).includes('勾股定理'));
  assert(await page.getByRole('button', { name: '开始生成 ↗' }).isEnabled());
  await page.getByRole('button', { name: '资源库', exact: true }).click();
  await page.getByRole('button', { name: /立体几何/ }).click();
  const frameEl = page.locator('iframe.mathstage-frame');
  await frameEl.waitFor();
  await page.locator('.status-badge[data-status="low_confidence"]')
    .getByText('待人工复核', { exact: true }).waitFor({ timeout: 1500 });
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
  const paper = page.locator('.paper');
  const more = paper.getByLabel('更多产物操作');
  assert.equal(await paper.getByRole('button', { name: '打印 / PDF' }).isVisible(), false);
  await more.click();
  await paper.getByRole('button', { name: '打印 / PDF' }).waitFor();
  await more.press('Escape');
  assert.equal(await paper.getByRole('button', { name: '打印 / PDF' }).isVisible(), false);
  async function presentCourseware() {
    await page.getByRole('button', { name: '全屏授课' }).click();
    // Wait for Chromium to enter native fullscreen before sending a pointer event into the iframe.
    await page.waitForFunction(() => !document.fullscreenEnabled
      || document.fullscreenElement === document.documentElement);
    const fullscreen = page.locator('.delivery-direct');
    const fullscreenFrame = fullscreen.frameLocator('iframe.mathstage-frame');
    await fullscreenFrame.getByText('第 1 步：个位 4×23 = 92').waitFor();
    assert.equal(await page.locator('.shell, .delivery-review').count(), 0);
    const nextBtn = fullscreenFrame.getByRole('button', { name: '下一步演示' });
    await nextBtn.waitFor({ state: 'visible' });
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    await nextBtn.click();
    try {
      await fullscreenFrame.getByText('第 2 步：十位 10×23 = 230，合并 322').waitFor({ timeout: 3000 });
    } catch {
      // Headless Chromium occasionally drops the first pointer event during fullscreen transition.
      await nextBtn.click();
      await fullscreenFrame.getByText('第 2 步：十位 10×23 = 230，合并 322').waitFor();
    }
    await fullscreen.getByRole('button', { name: '退出全屏' }).click();
    await paper.waitFor();
  }
  await presentCourseware();
  await page.emulateMedia({ media: 'print' });
  assert.equal(await page.locator('.shell').isVisible(),false);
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
  await page.getByRole('button', { name: '资源库', exact: true }).click();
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
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.getByRole('dialog').waitFor();
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    'mobile landing overflow',
  );
  await page.getByLabel('邮箱或手机号', {exact: true}).fill('13800138000');
  await page.getByRole('button', {name:'获取验证码'}).click();
  const smsStatus = page.getByText('短信验证码已发送至 138****8000，10 分钟内有效。');
  await smsStatus.waitFor();
  await codeInput.fill('654321');
  await accountInput.fill('teacher@example.test');
  assert.equal(await codeInput.inputValue(), '');
  assert.equal(await smsStatus.count(), 0);
  await accountInput.fill('13800138000');
  await getCode.click();
  await smsStatus.waitFor();
  await page.getByPlaceholder('6 位数字验证码').fill('123456');
  await page.getByRole('button', {name:'登录工作台'}).click();
  await page.getByText('今天准备教什么？').waitFor();
  workbench = true;
  await page.setViewportSize({ width: 1024, height: 800 });
  await page.reload();
  await page.getByLabel('教学任务').fill('我们模拟辩论');
  await page.getByRole('button',{name:'实时对谈'}).click();
  const talk = page.getByRole('dialog',{name:'实时对谈'});
  await talk.getByRole('checkbox',{name:'是否需要报告'}).check();
  await talk.getByRole('button',{name:'预览安排'}).click();
  await talk.getByPlaceholder('回答上面的问题').fill('反方');
  await talk.getByRole('button',{name:'更新安排'}).click();
  assert(await talk.getByRole('button',{name:'开始对谈'}).isEnabled());
  await talk.getByPlaceholder('如需补充或修改本场安排，可在此重新输入').fill('换个角色');
  assert(await talk.getByRole('button',{name:'更新安排'}).isVisible());
  await talk.getByRole('button',{name:'关闭'}).click();
  assert.equal(await page.getByLabel('教学任务').inputValue(), '我们模拟辩论');
  await page.getByLabel('教学任务').fill('批改这两页作业');
  await page.locator('input[type=file]').setInputFiles([
    { name: '第一页.png', mimeType: 'image/png', buffer: png },
    { name: '第二页.png', mimeType: 'image/png', buffer: png },
  ]);
  await page.locator('.composer img').nth(1).waitFor();
  assert.equal(await page.locator('.composer img').count(), 2);
  await page.getByLabel('教学任务').press('Enter');
  await page.getByLabel('正在发送的消息').getByText('批改这两页作业').waitFor();
  await page.getByText('已批改 2 题').waitFor();
  await page.getByRole('button', {name:'重新读取'}).waitFor();
  reportUnavailable = false;
  await page.getByRole('button', {name:'重新读取'}).click();
  await page.getByRole('img', { name: '红笔批注图' }).waitFor();
  await page.getByText('当前版本暂不支持此内容').waitFor();
  assert.equal(await page.locator('.creative-audio audio').getAttribute('preload'), 'none');
  for (const player of [page.locator('.chat-media-audio audio'), page.locator('.creative-audio audio')]) {
    await player.waitFor();
    assert.equal(await player.getAttribute('src'), audioUrl);
    await player.evaluate(async audio => {
      await audio.play();
      audio.pause();
      if (!Number.isFinite(audio.duration) || audio.duration <= 0) throw new Error('Audio did not decode');
    });
  }
  const [audioDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '下载 MP3' }).click(),
  ]);
  assert.deepEqual(readFileSync(await audioDownload.path()), mp3);
  await page.getByText('关联的互动舞台暂不可用').waitFor();
  await Promise.all([
    page.waitForRequest(r => r.url().includes(`/artifacts/${refs.stage.artifact_id}/versions/${refs.stage.version}/delivery?`)),
    page.getByRole('button', { name: '打开互动演示' }).click(),
  ]);
  await page.getByRole('button', { name: '返回编辑' }).click();
  await page.getByRole('button', { name: '打开互动演示' }).waitFor();
  await page.emulateMedia({ media: 'print' });
  assert.equal(await page.locator('.creative-audio audio:visible').count(), 0);
  await page.emulateMedia({ media: 'screen' });
  assert.equal(await page.getByRole('button', {name:'重新读取'}).count(), 0);
  assert.equal(await page.getByRole('img', {name:'无源结构图'}).count(), 0);
  assert.equal(await page.locator('.paper details.answers').count(), 1);
  assert.equal(await page.getByRole('link', {name:'无效来源'}).count(), 0);
  await page.getByRole('link', {name:'example.org'}).waitFor();
  await page.locator('figure').filter({hasText:'损坏照片'}).getByText('照片暂不可用').waitFor();
  await page.locator('.paper table .katex').waitFor();
  assert.equal(await page.locator('.paper .katex-error').count(), 0);
  await page.getByRole('button', { name: '需订正 1' }).click();
  assert.equal(await page.getByText('第一题题干').isVisible(), false);
  await page.getByLabel('原卷页码').selectOption('2');
  await page.getByRole('button', { name: '放大作业原页 2' }).click();
  await page.getByRole('button', { name: '关闭预览' }).click();
  await page.getByRole('button', { name: '全部 2' }).click();
  for (const width of [1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    const layout = await page.evaluate(() => {
      const paper = document.querySelector('.paper');
      const composer = document.querySelector('.composer').getBoundingClientRect();
      const history = document.querySelector('.conversation');
      return {
        paperScroll: paper.scrollHeight - paper.clientHeight,
        historyScroll: history.scrollHeight - history.clientHeight,
        composerVisible: composer.bottom <= innerHeight && composer.top >= 0,
      };
    });
    assert(layout.paperScroll > 0 && layout.historyScroll > 0 && layout.composerVisible, JSON.stringify({ width, ...layout }));
  }
  await page.getByRole('img', { name: '红笔批注图' }).waitFor();
  await page.getByText('当前版本暂不支持此内容').waitFor();
  await page.locator('.paper table .katex').waitFor();
  assert.equal(await page.locator('.paper .katex-error').count(), 0);
  await page.getByRole('button', { name: '需订正 1' }).click();
  pagingMaterials = true;
  await page.getByRole('button', {name:'@ 引用', exact:true}).click();
  const mention = page.locator('.mention-popover');
  await mention.getByText('立体几何', {exact:true}).waitFor();
  assert.equal(extraMaterialRequests, 0);
  await mention.getByRole('button', {name:'加载更多'}).click();
  await mention.getByText('第二页材料').waitFor();
  pagingMaterials = false;
  assert.equal(await mention.getByText('立体几何').count(), 1);
  await mention.getByRole('button', {name:'选择 当前产物 的版本或片段'}).click();
  await mention.getByRole('button', {name:'第二题题干'}).click();
  await page.locator('.material-chip').click();
  assert.equal(await page.locator('.material-chip').count(), 0);
  await page.getByRole('button', {name:'来源 1', exact:true}).click();
  const picker = page.locator('dialog.material-picker');
  await picker.getByText('材料不可用').waitFor();
  await picker.getByRole('button', {name:'关闭'}).click();
  await more.click();
  await paper.getByRole('button',{name:'打印 / PDF'}).click();
  await page.getByLabel('PublicInterview').check();
  const beforePreview = mediaRequests;
  await page.getByRole('button',{name:'学生打印预览'}).click();
  await page.getByRole('link',{name:'下载 PDF'}).waitFor();
  assert.equal(await page.locator('.shell, iframe, audio, img').count(),0);
  assert.doesNotMatch(await page.locator('body').ariaSnapshot(), /Private/);
  const printed = execFileSync(process.env.MATHSTAGE_PYTHON || 'python3',
    ['-c','import sys,pymupdf;print("".join(p.get_text() for p in pymupdf.open(stream=sys.stdin.buffer.read(),filetype="pdf")))'],
    {input:await page.pdf(),encoding:'utf8'});
  assert.match(printed,/PublicInterview/);
  assert.doesNotMatch(printed,/Private/);
  assert.equal(mediaRequests,beforePreview);
  await page.context().setOffline(true);
  await page.getByText('连接恢复后重新验证权限').waitFor();
  assert.equal(await page.locator('.delivery-preview').count(),0);
  deliveryDenied = true;
  await page.context().setOffline(false);
  await page.getByText('无法验证交付权限或版本，请返回重试').waitFor();
  assert.equal(await page.locator('.shell, .delivery-preview').count(),0);
  deliveryDenied = false;
  await page.getByRole('button',{name:'返回复核'}).click();
  await page.getByRole('button',{name:'返回编辑'}).click();
  await page.getByRole('button',{name:'需订正 1'}).waitFor();
  await page.getByLabel('教学任务').fill('保留此草稿');
  await page.getByRole('button', { name: '制作讲解课件', exact: true }).click();
  await page.getByText('互动课件已就绪', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('教学任务').inputValue(), '保留此草稿');
  const composer = page.getByLabel('教学任务');
  await frame.locator('#ask').waitFor({ state: 'attached' });
  assert.equal(await frame.locator('#ask').isVisible(), false);
  assert.equal(await frame.locator('#add-question').isVisible(), false);
  // Opening any artifact (not just creative_work) must default composer to 普通对话 so users can switch skills or ask freely.
  assert.equal(await page.getByRole('button', { name: '普通对话', exact: true }).getAttribute('aria-pressed'), 'true');
  assert(await page.getByRole('button', { name: '发送消息', exact: true }).isEnabled());
  assert.equal(await composer.inputValue(), '保留此草稿');
  await composer.pressSequentially(' @立体');
  await mention.getByRole('button', {name:'选择 立体几何 的版本或片段'}).click();
  await mention.getByLabel('材料版本').selectOption('2');
  await mention.getByRole('button', {name:'观察截面 v2'}).click();
  assert.equal(await composer.inputValue(), '保留此草稿 ');
  await page.getByRole('button', { name: '发送消息', exact: true }).click();
  await page.getByText('普通对话已回复', { exact: true }).waitFor();
  const flag = page.getByRole('button', {name: '标错', exact: true}).first();
  await flag.click();
  await page.getByRole('button', {name: '已标错', exact: true}).first().waitFor();
  await frame.locator('input[data-dx-param]').fill('0');
  await composer.fill('现在的速度呢');
  await page.getByRole('button', { name: '问问当前画面', exact: true }).click();
  await page.getByText('画面读数为零', { exact:true }).waitFor();
  assert.equal(commands, 0);
  await page.getByRole('button', { name: '修订当前产物', exact: true }).click();
  assert(await page.evaluate(() => {
    const user = document.querySelector('.conversation .user .message-avatar').getBoundingClientRect();
    const assistant = document.querySelector('.conversation .assistant .message-avatar').getBoundingClientRect();
    const actions = document.querySelector('.paper-actions').getBoundingClientRect();
    const heading = document.querySelector('.paper-heading').getBoundingClientRect();
    return user.left > assistant.right && Math.abs(actions.right - heading.right) < 2;
  }));
  assert.equal(await page.locator('.artifact-card').filter({ hasText: '乘法竖式' }).count(), 1);
  await page.getByLabel('教学任务').fill('放慢动画');
  await page.getByRole('button', { name: '提交修订', exact: true }).click();
  await page.getByText('已从 v1 修订至 v2。放慢动画节奏').waitFor();
  assert.equal(commands, 1);
  await page.getByLabel('更多产物操作').click();
  await page.getByLabel('产物版本').selectOption('1');
  await page.getByLabel('更多产物操作').click();
  await page.getByLabel('产物版本').selectOption('');
  await presentCourseware();
  assert.equal(await composer.inputValue(), '');
  assert.equal(commands, 1);
  await page.reload();
  await page.getByText('已从 v1 修订至 v2。放慢动画节奏').waitFor();
  assert.equal(await page.locator('.artifact-card').filter({ hasText: '乘法竖式' }).count(), 2);
  await composer.fill('创作一首四季儿歌');
  await composer.press('Enter');
  await page.getByText('四季儿歌已就绪', { exact: true }).waitFor();
  await page.locator('.paper').getByText('春夏秋冬').waitFor();
  assert.equal(await page.getByRole('button', { name: '普通对话', exact: true }).getAttribute('aria-pressed'), 'true');
  await composer.fill('改第一句');
  await page.getByRole('button', { name: '修订当前产物', exact: true }).click();
  assert(await page.getByRole('button', { name: '提交修订', exact: true }).isEnabled());
  await composer.clear();
  await page.getByRole('button', { name: '关闭资源' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('.artifact-card').filter({ hasText: '乘法竖式' }).last().click();
  assert.equal(await page.getByLabel('教学任务').isVisible(), false);
  await page.getByRole('button', { name: '返回对话' }).click();
  assert.equal(await page.getByLabel('教学任务').isVisible(), true);
  assert.deepEqual(errors.filter(e => e !== '模拟脚本异常'), []);
  console.log(
    '通过：双视口工作台、两页批改、错题派生、对话内修订、版本恢复、手机切换、真实 CSP/Bridge 和互动舞台回归。',
  );
} finally {
  await browser.close();
}
