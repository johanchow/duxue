import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { randomUUID } from 'node:crypto';
import pg from 'pg';
import { config } from '../src/lib/config';
import { hash, authorize } from '../src/lib/auth';
import { pool } from '../src/lib/db';
import { handle } from '../src/lib/api';

test('visitor permissions fail closed for mutations and permit only reads, debug and logout', () => {
  for (const [method, path] of [
    ['POST', 'drafts'],
    ['PUT', 'drafts/id'],
    ['POST', 'drafts/id/publish'],
    ['POST', 'drafts/id/discard'],
    ['POST', 'drafts/id/validate'],
    ['POST', 'releases/id/rollback'],
    ['PATCH', 'users/id'],
    ['POST', 'unknown/debug'],
  ]) {
    assert.throws(
      () => authorize({ role: 'visitor' }, method, path.split('/')),
      { status: 403 },
    );
  }
  for (const [method, path] of [
    ['GET', 'state'],
    ['POST', 'drafts/id/debug'],
    ['POST', 'releases/id/debug'],
    ['DELETE', 'session'],
  ]) {
    authorize({ role: 'visitor' }, method, path.split('/'));
  }
  assert.throws(() => authorize({ role: 'unknown' }, 'POST', ['drafts']), {
    status: 403,
  });
});

test('real database sessions enforce roles, immutable release debugging and immediate demotion', async () => {
  const previousUrl = process.env.ADMIN_DATABASE_URL;
  const url = new URL(config().databaseUrl);
  const db = new pg.Client({ connectionString: url.toString() });
  await db.connect();
  const schema = 'roles_' + randomUUID().replaceAll('-', '');
  const previousFetch = globalThis.fetch;
  try {
    await db.query(`CREATE SCHEMA "${schema}"`);
    await db.query(`SET search_path TO "${schema}"`);
    const owner = randomUUID(),
      visitor = randomUUID(),
      draft = randomUUID(),
      releasedDraft = randomUUID(),
      release = randomUUID();
    for (const file of fs
      .readdirSync('migrations')
      .filter((x) => x.endsWith('.sql'))
      .sort()) {
      if (file.startsWith('007'))
        await db.query(
          'INSERT INTO admin_users(id,email,password_hash) VALUES($1,$2,$3)',
          [owner, 'existing@example.test', 'unused'],
        );
      await db.query(fs.readFileSync('migrations/' + file, 'utf8'));
    }
    assert.equal(
      (await db.query('SELECT role FROM admin_users WHERE id=$1', [owner]))
        .rows[0].role,
      'admin',
    );
    await db.query(
      'INSERT INTO admin_users(id,email,password_hash) VALUES($1,$2,$3)',
      [visitor, 'visitor@example.test', 'unused'],
    );
    assert.equal(
      (await db.query('SELECT role FROM admin_users WHERE id=$1', [visitor]))
        .rows[0].role,
      'visitor',
    );
    await assert.rejects(
      db.query(
        "INSERT INTO admin_users(id,email,password_hash,role) VALUES($1,'invalid@example.test','unused','owner')",
        [randomUUID()],
      ),
    );
    const bundle = {
      format_version: 3,
      compatibility: 'contract',
      files: {
        'agent.json': { id: 'test', prompt: { template: 'frozen' } },
        'workflows/test.json': { id: 'test', nodes: [], edges: [] },
      },
    };
    for (const [id, state] of [
      [draft, 'working'],
      [releasedDraft, 'published'],
    ])
      await db.query(
        'INSERT INTO agent_drafts(id,title,bundle,base_bundle,created_by,state) VALUES($1,$2,$3,$3,$4,$5)',
        [id, 'test', bundle, owner, state],
      );
    await db.query(
      "INSERT INTO agent_releases(id,draft_id,revision,digest,bundle,validation,created_by) VALUES($1,$2,1,'digest',$3,'{}',$4)",
      [release, releasedDraft, bundle, owner],
    );
    await db.query(
      "UPDATE agent_environments SET release_id=$1 WHERE name='test' AND region='cn'",
      [release],
    );
    const tokens = { visitor: randomUUID(), admin: randomUUID() };
    for (const [role, id] of [
      ['visitor', visitor],
      ['admin', owner],
    ])
      await db.query(
        "INSERT INTO admin_sessions(token_hash,user_id,expires_at) VALUES($1,$2,now()+interval '1 hour')",
        [hash(tokens[role as keyof typeof tokens]), id],
      );
    url.searchParams.set('options', '-csearch_path=' + schema);
    process.env.ADMIN_DATABASE_URL = url.toString();
    const requests: any[] = [];
    let runtimeReady = true;
    globalThis.fetch = async (target, init) => {
      const body = JSON.parse(String(init?.body));
      requests.push({ path: String(target), body });
      return Response.json(
        String(target).endsWith('/validate')
          ? { digest: 'digest', runtime_ready: runtimeReady }
          : {
              digest: 'digest',
              status: 'succeeded',
              covered_components: ['test'],
            },
      );
    };
    const request = async (
      role: 'visitor' | 'admin',
      method: string,
      path: string,
      body?: unknown,
    ) =>
      handle(
        new Request('http://127.0.0.1:3021/api/' + path, {
          method,
          headers: {
            cookie: 'duxue_admin_session=' + tokens[role],
            origin: 'http://127.0.0.1:3021',
          },
          body: body === undefined ? undefined : JSON.stringify(body),
        }),
        path.split('/'),
      );
    const stateResponse = await request('visitor', 'GET', 'state');
    assert.equal(stateResponse.status, 200);
    assert.equal((await stateResponse.json()).environment.name, 'test');
    const health = await request('visitor', 'GET', 'health');
    assert.equal((await health.json()).environment, 'test');
    assert.equal(
      (await (await request('visitor', 'GET', 'session')).json()).role,
      'visitor',
    );
    for (const [method, path] of [
      ['POST', 'drafts'],
      ['PUT', 'drafts/' + draft],
      ['POST', `drafts/${draft}/validate`],
      ['POST', `drafts/${draft}/discard`],
      ['POST', `drafts/${draft}/publish`],
      ['POST', `releases/${release}/rollback`],
    ])
      assert.equal(
        (await request('visitor', method, path, { revision: 1, bundle }))
          .status,
        403,
      );
    assert.equal(
      (await request('visitor', 'GET', 'drafts/' + draft)).status,
      200,
    );
    assert.equal(
      (await request('visitor', 'GET', 'releases/' + release)).status,
      200,
    );
    for (const path of [`drafts/${draft}/debug`, `releases/${release}/debug`]) {
      const result = await request('visitor', 'POST', path, {
        revision: 1,
        bundle: { injected: true },
        input: { content: 'question', component_id: 'test' },
      });
      assert.equal(result.status, 200, JSON.stringify(await result.json()));
    }
    const download = await request(
      'visitor',
      'GET',
      `releases/${release}/snapshot`,
    );
    assert.equal(download.status, 200);
    assert.match(
      download.headers.get('Content-Disposition') || '',
      /attachment/,
    );
    const exported = await download.json();
    assert.equal(exported.id, release);
    assert.equal(exported.kind, 'release');
    assert.equal(exported.environment, 'test');
    assert.deepEqual(exported.bundle, bundle);
    const savedSnapshots = (
      await db.query(
        'SELECT source_kind,bundle FROM agent_debug_runs ORDER BY started_at',
      )
    ).rows;
    assert.deepEqual(
      savedSnapshots.map((row) => row.source_kind),
      ['draft', 'release'],
    );
    for (const row of savedSnapshots) assert.deepEqual(row.bundle, bundle);
    assert.equal(
      requests.filter((r) => !r.path.endsWith('/catalog')).length,
      4,
    );
    assert.equal(requests.filter((r) => r.path.endsWith('/catalog')).length, 1);
    for (const item of requests) assert.deepEqual(item.body.bundle, bundle);
    assert.equal(
      (await db.query('SELECT count(*) FROM agent_drafts')).rows[0].count,
      '2',
    );
    assert.equal(
      (
        await db.query(
          "SELECT release_id FROM agent_environments WHERE name='test' AND region='cn'",
        )
      ).rows[0].release_id,
      release,
    );
    assert.equal(
      (
        await db.query(
          'SELECT count(*) FROM agent_debug_runs WHERE created_by=$1',
          [visitor],
        )
      ).rows[0].count,
      '2',
    );
    runtimeReady = false;
    const blockedPublish = await request(
      'admin',
      'POST',
      `drafts/${draft}/publish`,
      { revision: 1 },
    );
    assert.equal(blockedPublish.status, 409);
    assert.match((await blockedPublish.json()).error, /运行协议未就绪/);
    const blockedRollback = await request(
      'admin',
      'POST',
      `releases/${release}/rollback`,
      {},
    );
    assert.equal(blockedRollback.status, 409);
    assert.match((await blockedRollback.json()).error, /不能回滚/);
    assert.equal(
      (
        await db.query(
          "SELECT release_id FROM agent_environments WHERE name='test' AND region='cn'",
        )
      ).rows[0].release_id,
      release,
    );
    runtimeReady = true;
    const alteredFlow = structuredClone(bundle);
    alteredFlow.files['workflows/test.json'].nodes = ['injected'] as any;
    assert.equal(
      (
        await request('admin', 'PUT', 'drafts/' + draft, {
          revision: 1,
          bundle: alteredFlow,
        })
      ).status,
      400,
    );
    assert.equal(
      (await db.query('SELECT revision FROM agent_drafts WHERE id=$1', [draft]))
        .rows[0].revision,
      1,
    );
    // A draft written by an older client/database path must not bypass the
    // read-only boundary at publication time either.
    await db.query('UPDATE agent_drafts SET bundle=$1 WHERE id=$2', [
      alteredFlow,
      draft,
    ]);
    assert.equal(
      (
        await request('admin', 'POST', `drafts/${draft}/publish`, {
          revision: 1,
        })
      ).status,
      400,
    );
    await db.query('UPDATE agent_drafts SET bundle=$1 WHERE id=$2', [
      bundle,
      draft,
    ]);
    assert.equal(
      (
        await request('admin', 'PUT', 'drafts/' + draft, {
          revision: 1,
          bundle: {
            ...bundle,
            files: {
              ...bundle.files,
              'agent.json': { id: 'test', prompt: { template: 'later edit' } },
            },
          },
        })
      ).status,
      200,
    );
    assert.deepEqual(
      (
        await db.query(
          'SELECT bundle FROM agent_debug_runs ORDER BY started_at LIMIT 1',
        )
      ).rows[0].bundle,
      bundle,
    );
    // Model and Prompt changes publish without same-revision debug evidence.
    const changedModelBundle = {
      ...bundle,
      files: {
        ...bundle.files,
        'agent.json': {
          id: 'test',
          models: [{ component_id: 'test', name: 'changed-model' }],
          prompt: { template: 'changed prompt' },
        },
      },
    };
    await db.query(
      'UPDATE agent_drafts SET bundle=$1,base_release_id=$2 WHERE id=$3',
      [changedModelBundle, release, draft],
    );
    const generation = (
      await db.query(
        "SELECT generation FROM agent_environments WHERE name='test' AND region='cn'",
      )
    ).rows[0].generation;
    const stalePublish = await request(
      'admin',
      'POST',
      `drafts/${draft}/publish`,
      {
        revision: 2,
        generation: Number(generation) - 1,
      },
    );
    assert.equal(stalePublish.status, 409);
    const publishWithoutDebug = await request(
      'admin',
      'POST',
      `drafts/${draft}/publish`,
      {
        revision: 2,
        generation,
      },
    );
    assert.equal(
      publishWithoutDebug.status,
      200,
      JSON.stringify(await publishWithoutDebug.clone().json()),
    );
    const published = await publishWithoutDebug.json();
    const stored = (
      await db.query(
        'SELECT bundle,debug_run_id FROM agent_releases WHERE id=$1',
        [published.id],
      )
    ).rows[0];
    assert.deepEqual(stored.bundle, changedModelBundle);
    assert.equal(stored.debug_run_id, null);
    assert.equal(
      (
        await db.query(
          "SELECT release_id FROM agent_environments WHERE name='test' AND region='cn'",
        )
      ).rows[0].release_id,
      published.id,
    );
    assert.equal(
      (await db.query('SELECT state FROM agent_drafts WHERE id=$1', [draft]))
        .rows[0].state,
      'published',
    );
    await db.query("UPDATE admin_users SET role='visitor' WHERE id=$1", [
      owner,
    ]);
    assert.equal(
      (
        await request('admin', 'PUT', 'drafts/' + draft, {
          revision: 2,
          bundle,
        })
      ).status,
      403,
    );
    await db.query('UPDATE admin_users SET active=false WHERE id=$1', [
      visitor,
    ]);
    assert.equal((await request('visitor', 'GET', 'session')).status, 401);
  } finally {
    globalThis.fetch = previousFetch;
    await pool().end();
    if (previousUrl === undefined) delete process.env.ADMIN_DATABASE_URL;
    else process.env.ADMIN_DATABASE_URL = previousUrl;
    await db.query('SET search_path TO public');
    await db.query(`DROP SCHEMA "${schema}" CASCADE`);
    await db.end();
  }
});
