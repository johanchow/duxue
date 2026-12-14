import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { randomUUID } from 'node:crypto';
import pg from 'pg';
import { config } from '../src/lib/config';

test('010 migration adds two-dimensional (environment, region) pointers while preserving single-env isolation', async () => {
  const db = new pg.Client({ connectionString: config().databaseUrl });
  await db.connect();
  try {
    await db.query('BEGIN');
    const schema = 'test_region_' + randomUUID().replaceAll('-', '');
    await db.query(`CREATE SCHEMA "${schema}"`);
    await db.query(`SET LOCAL search_path TO "${schema}"`);
    for (const file of fs
      .readdirSync('migrations')
      .filter((x) => x.endsWith('.sql'))
      .sort()) {
      await db.query(fs.readFileSync('migrations/' + file, 'utf8'));
    }

    // 010 backfills existing pointer as region='cn' and provisions region='sg' & 'us'.
    const pointers = (
      await db.query(
        'SELECT name, region, release_id, generation FROM agent_environments ORDER BY region',
      )
    ).rows;
    assert.deepEqual(
      pointers.map((row) => [row.name, row.region]),
      [
        ['test', 'cn'],
        ['test', 'sg'],
        ['test', 'us'],
      ],
    );

    // Mixing environment names in the same DB must still be rejected.
    await db.query('SAVEPOINT reject_mixed_env');
    await assert.rejects(
      db.query("INSERT INTO agent_environments(name, region) VALUES('prod', 'us')"),
      /only one environment name/,
    );
    await db.query('ROLLBACK TO SAVEPOINT reject_mixed_env');

    // Invalid region characters must be rejected.
    await db.query('SAVEPOINT reject_bad_region');
    await assert.rejects(
      db.query("INSERT INTO agent_environments(name, region) VALUES('test', 'SG_BAD')"),
    );
    await db.query('ROLLBACK TO SAVEPOINT reject_bad_region');

    // Independent releases can be pinned per region without affecting the other region.
    const user = randomUUID();
    const draft = randomUUID();
    const rel1 = randomUUID();
    const rel2 = randomUUID();
    await db.query(
      'INSERT INTO admin_users(id,email,password_hash) VALUES($1,$2,$3)',
      [user, 'region-test@example.test', 'unused'],
    );
    await db.query(
      'INSERT INTO agent_drafts(id,title,bundle,created_by) VALUES($1,$2,$3,$4)',
      [draft, 'region test', {}, user],
    );
    await db.query(
      "INSERT INTO agent_releases(id,draft_id,revision,digest,bundle,validation,debug_run_id,created_by) VALUES($1,$2,1,'d1','{}','{}',NULL,$3)",
      [rel1, draft, user],
    );
    await db.query(
      "INSERT INTO agent_releases(id,draft_id,revision,digest,bundle,validation,debug_run_id,created_by) VALUES($1,$2,2,'d2','{}','{}',NULL,$3)",
      [rel2, draft, user],
    );

    await db.query(
      "UPDATE agent_environments SET release_id=$1, generation=generation+1 WHERE name='test' AND region='cn'",
      [rel1],
    );
    await db.query(
      "UPDATE agent_environments SET release_id=$1, generation=generation+1 WHERE name='test' AND region='sg'",
      [rel2],
    );

    const updated = (
      await db.query(
        'SELECT region, release_id, generation FROM agent_environments ORDER BY region',
      )
    ).rows;
    assert.equal(updated[0].region, 'cn');
    assert.equal(updated[0].release_id, rel1);
    assert.equal(updated[0].generation, '1');
    assert.equal(updated[1].region, 'sg');
    assert.equal(updated[1].release_id, rel2);
    assert.equal(updated[1].generation, '1');

    // Instance acknowledgements record region.
    await db.query(
      "INSERT INTO agent_server_instances(instance_id,region,release_id,digest,status) VALUES('sg-worker:1','sg',$1,'d2','loaded')",
      [rel2],
    );
    const inst = (
      await db.query(
        "SELECT region, release_id FROM agent_server_instances WHERE instance_id='sg-worker:1'",
      )
    ).rows[0];
    assert.equal(inst.region, 'sg');
    assert.equal(inst.release_id, rel2);
  } finally {
    await db.query('ROLLBACK').catch(() => undefined);
    await db.end();
  }
});
