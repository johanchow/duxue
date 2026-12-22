import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { randomUUID } from 'node:crypto';
import pg from 'pg';
import { config } from '../src/lib/config';
import {
  activatePromotion,
  inspectInstanceAcks,
  rollbackPromotion,
  stagePromotion,
  type ValidationPayload,
} from '../src/lib/promotion';

async function withIsolatedSchema(
  fn: (db: pg.Client, actorId: string) => Promise<void>,
) {
  const db = new pg.Client({ connectionString: config().databaseUrl });
  await db.connect();
  try {
    await db.query('BEGIN');
    const schema = 'test_promo_' + randomUUID().replaceAll('-', '');
    await db.query(`CREATE SCHEMA "${schema}"`);
    await db.query(`SET LOCAL search_path TO "${schema}"`);
    for (const file of fs
      .readdirSync('migrations')
      .filter((x) => x.endsWith('.sql'))
      .sort()) {
      await db.query(fs.readFileSync('migrations/' + file, 'utf8'));
    }
    const actorId = randomUUID();
    await db.query(
      "INSERT INTO admin_users(id,email,password_hash,role) VALUES($1,$2,$3,'admin')",
      [actorId, 'promo-admin@example.test', 'unused'],
    );
    await fn(db, actorId);
  } finally {
    await db.query('ROLLBACK');
    await db.end();
  }
}

const bundleV1 = {
  format_version: 3,
  compatibility: 'compat-1',
  files: {
    'workflows/tutoring.json': { id: 'tutoring', kind: 'workflow', nodes: [] },
    'agents/tutoring.turn.json': { id: 'tutoring.turn', kind: 'agent', v: 1 },
  },
};

const bundleV2 = {
  format_version: 3,
  compatibility: 'compat-1',
  files: {
    'workflows/tutoring.json': { id: 'tutoring', kind: 'workflow', nodes: [] },
    'agents/tutoring.turn.json': { id: 'tutoring.turn', kind: 'agent', v: 2 },
  },
};

const validV1: ValidationPayload = {
  valid: true,
  runtime_ready: true,
  runtime_errors: [],
  contract_drift: [],
  digest: 'digest-v1-aaaa',
  compatibility: 'compat-1',
};

const validV2: ValidationPayload = {
  valid: true,
  runtime_ready: true,
  runtime_errors: [],
  contract_drift: [],
  digest: 'digest-v2-bbbb',
  compatibility: 'compat-1',
};

test('stagePromotion rejects non-ready or drifted bundles before touching the database', async () => {
  await withIsolatedSchema(async (db, actorId) => {
    await assert.rejects(
      stagePromotion(db, {
        actorId,
        environment: 'test',
        region: 'cn',
        bundle: bundleV1,
        validation: {
          ...validV1,
          runtime_ready: false,
          runtime_errors: ['missing [image-review.v1]'],
        },
      }),
      /运行协议未就绪/,
    );
    await assert.rejects(
      stagePromotion(db, {
        actorId,
        environment: 'test',
        region: 'cn',
        bundle: bundleV1,
        validation: {
          ...validV1,
          contract_drift: [{ message: 'schema mismatch' }],
        },
      }),
      /存在契约漂移/,
    );
  });
});

test('stage -> activate -> instance acks -> rollback full lifecycle in PostgreSQL', async () => {
  await withIsolatedSchema(async (db, actorId) => {
    // 1. Stage and activate initial release R1.
    const staged1 = await stagePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      bundle: bundleV1,
      validation: validV1,
      sourceSequence: 10,
    });
    assert.equal(staged1.status, 'staged');

    // Idempotent repeat of same staged digest.
    const staged1Again = await stagePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      bundle: bundleV1,
      validation: validV1,
    });
    assert.equal(staged1Again.status, 'already_staged');

    // Reject activating with wrong expected digest.
    await assert.rejects(
      activatePromotion(db, {
        actorId,
        environment: 'test',
        region: 'cn',
        expectedDigest: 'wrong-digest',
        validation: validV1,
      }),
      /草稿摘要不匹配/,
    );

    const active1 = await activatePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      expectedDigest: validV1.digest,
      validation: validV1,
    });
    assert.equal(active1.status, 'activated');
    assert.equal(active1.sequence, 1);

    // Staging an already-active digest is a safe no-op.
    const noopStage = await stagePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      bundle: bundleV1,
      validation: validV1,
    });
    assert.equal(noopStage.status, 'already_active');

    // 2. Stage V2 while R1 remains active (pointer must NOT move yet).
    const staged2 = await stagePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      bundle: bundleV2,
      validation: validV2,
      sourceSequence: 33,
    });
    assert.equal(staged2.status, 'staged');
    const envBeforeActivate = (
      await db.query(
        "SELECT release_id FROM agent_environments WHERE name='test' AND region='cn'",
      )
    ).rows[0];
    assert.equal(envBeforeActivate.release_id, active1.releaseId);

    // Attempting to stage a different bundle without replaceDraft is rejected.
    await assert.rejects(
      stagePromotion(db, {
        actorId,
        environment: 'test',
        region: 'cn',
        bundle: bundleV2,
        validation: { ...validV2, digest: 'digest-v3-cccc' },
      }),
      /已存在未发布工作草稿/,
    );

    // 3. Activate V2 as R2.
    const active2 = await activatePromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      expectedDigest: validV2.digest,
      validation: validV2,
    });
    assert.equal(active2.status, 'activated');
    assert.equal(active2.sequence, 2);
    assert.equal(active2.previousReleaseId, active1.releaseId);

    // 4. Verify instance acknowledgements.
    await db.query(
      "INSERT INTO agent_server_instances(instance_id, region, release_id, digest, status, last_seen) " +
        "VALUES ('api:1', 'cn', $1, $2, 'loaded', now()), ('worker:1', 'cn', $3, $4, 'failed', now())",
      [active2.releaseId, active2.digest, active1.releaseId, active1.digest],
    );
    const ackWithFailure = await inspectInstanceAcks(db, {
      region: 'cn',
      targetReleaseId: active2.releaseId,
      targetDigest: active2.digest,
      minInstances: 2,
    });
    assert.equal(ackWithFailure.ok, false);
    assert.equal(ackWithFailure.loaded.length, 1);
    assert.equal(ackWithFailure.failed.length, 1);

    // Roll back pointer to R1 on failure.
    const rolled = await rollbackPromotion(db, {
      actorId,
      environment: 'test',
      region: 'cn',
      targetReleaseId: active1.releaseId,
      reason: 'worker failed to load R2',
    });
    assert.equal(rolled.releaseId, active1.releaseId);
    assert.equal(rolled.generation, active2.generation + 1);

    // Audit records exist for stage, activate, and rollback.
    const actions = (
      await db.query(
        'SELECT action FROM admin_audit ORDER BY created_at, id',
      )
    ).rows.map((r) => r.action);
    assert.ok(actions.includes('promotion.stage'));
    assert.ok(actions.includes('promotion.activate'));
    assert.ok(actions.includes('promotion.rollback'));
  });
});
