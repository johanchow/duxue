import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

test('Guardian session survives Web restart and preserves token rotation and logout', { timeout: 20000 }, async () => {
  const sessionDir = await mkdtemp(join(tmpdir(), 'duxue-web-session-'));
  let refreshes = 0;
  let revoked;
  const upstream = createServer(async (request, response) => {
    let raw = '';
    for await (const chunk of request) raw += chunk;
    const send = (payload, status = 200) => response.writeHead(status, {
      'Content-Type': 'application/json',
    }).end(JSON.stringify(payload));
    if (request.url === '/auth/login')
      return send({ access_token: 'expired', refresh_token: 'original' });
    if (request.url === '/auth/refresh') {
      refreshes++;
      assert.equal(JSON.parse(raw).refresh_token, 'original');
      return send({ access_token: 'valid', refresh_token: 'rotated' });
    }
    if (request.url === '/auth/logout') {
      revoked = JSON.parse(raw).refresh_token;
      return send({});
    }
    if (request.url === '/wards')
      return send([], request.headers.authorization === 'Bearer valid' ? 200 : 401);
    return send({}, 404);
  });
  upstream.listen(0, '127.0.0.1');
  await once(upstream, 'listening');
  let web;
  let base;
  async function stop() {
    if (web && web.exitCode === null && web.signalCode === null) {
      const done = once(web, 'exit');
      web.kill('SIGTERM');
      await done;
    }
  }
  async function start() {
    const port = base ? new URL(base).port : '0';
    web = spawn(process.execPath, ['./node_modules/next/dist/bin/next', 'start', '-H', '127.0.0.1', '-p', port], {
      env: {
        ...process.env,
        DUXUE_API_URL: 'http://127.0.0.1:' + upstream.address().port,
        DUXUE_WEB_SESSION_DIR: sessionDir,
        GUARDIAN_WEB_ORIGIN: '',
      },
    });
    let output = '';
    for await (const chunk of web.stdout) {
      output += chunk;
      const url = output.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
      if (url && output.includes('Ready')) {
        base = url;
        return;
      }
    }
    throw new Error('Next.js did not start: ' + output);
  }
  try {
    await start();
    const login = await fetch(base + '/api/auth/login', {
      method: 'POST',
      headers: { Origin: base, 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: 'guardian@example.test', code: '123456' }),
    });
    assert.equal(login.status, 200);
    const issuedCookie = login.headers.get('set-cookie');
    assert.match(issuedCookie, /; HttpOnly;/);
    const cookie = issuedCookie.split(';')[0];
    const get = (path) => fetch(base + '/api/' + path, { headers: { Cookie: cookie } });
    assert.equal((await get('session')).status, 200);
    await stop();
    await start();
    assert.equal((await get('session')).status, 200);
    const resumed = await Promise.all([get('wards'), get('wards')]);
    assert.deepEqual(resumed.map(({ status }) => status), [200, 200]);
    assert.equal(refreshes, 1);
    await stop();
    await start();
    assert.equal((await get('wards')).status, 200);
    assert.equal(refreshes, 1);
    assert.equal((await fetch(base + '/api/logout', {
      method: 'POST',
      headers: { Origin: base, Cookie: cookie },
    })).status, 204);
    assert.equal(revoked, 'rotated');
    await stop();
    await start();
    assert.equal((await get('session')).status, 401);
  } finally {
    await stop();
    upstream.close();
    await rm(sessionDir, { recursive: true, force: true });
  }
});
