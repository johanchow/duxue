import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import pg from 'pg';
import { config } from '../src/lib/config';
import { passwordHash } from '../src/lib/auth';
import { serverCall } from '../src/lib/server';
import { workingDraft } from '../src/lib/working-draft';
import { notifyDevApiReload } from '../src/lib/dev-reload';
import { importConfigUpgrade } from '../src/lib/config-upgrade';
import {
  activatePromotion,
  rollbackPromotion,
  stagePromotion,
  waitForInstances,
} from '../src/lib/promotion';
import { transaction, pool } from '../src/lib/db';

function parseFlag(args: string[], name: string): string | undefined {
  const index = args.indexOf(name);
  if (index === -1) return undefined;
  const value = args[index + 1];
  if (!value || value.startsWith('--'))
    throw new Error(`参数 ${name} 缺少取值`);
  return value;
}

function parseReleaseSequence(raw: string): number {
  const normalized = raw.trim().replace(/^[Rr]/, '');
  const seq = Number(normalized);
  if (!Number.isInteger(seq) || seq <= 0)
    throw new Error(`无效的发布序号：${raw}`);
  return seq;
}

async function resolveAdminActor(
  client: Pick<pg.PoolClient, 'query'>,
): Promise<{ id: string; email: string }> {
  const email = (
    process.env.ADMIN_ACTOR_EMAIL ||
    process.env.ADMIN_INIT_EMAIL ||
    ''
  )
    .trim()
    .toLowerCase();
  if (email) {
    const actor = (
      await client.query(
        "SELECT id, email FROM admin_users WHERE email=$1 AND role='admin' AND active",
        [email],
      )
    ).rows[0];
    if (!actor) throw new Error(`管理员账号无效或未启用：${email}`);
    return actor;
  }
  const admins = (
    await client.query(
      "SELECT id, email FROM admin_users WHERE role='admin' AND active ORDER BY created_at LIMIT 2",
    )
  ).rows;
  if (admins.length === 1) return admins[0];
  throw new Error('请通过 ADMIN_ACTOR_EMAIL 或 ADMIN_INIT_EMAIL 指定有效管理员');
}

async function main() {
  const command = process.argv[2],
    settings = config();
  if (command === 'migrate') {
    const maintenance = new URL(settings.databaseUrl);
    maintenance.pathname = '/postgres';
    const connection = new pg.Client({
      connectionString: maintenance.toString(),
    });
    await connection.connect();
    if (
      !(
        await connection.query('SELECT 1 FROM pg_database WHERE datname=$1', [
          settings.databaseName,
        ])
      ).rowCount
    )
      await connection.query(`CREATE DATABASE "${settings.databaseName}"`);
    await connection.end();
    const db = new pg.Client({ connectionString: settings.databaseUrl });
    await db.connect();
    try {
      await db.query('BEGIN');
      await db.query('SELECT pg_advisory_xact_lock(824017336)');
      await db.query(
        'CREATE TABLE IF NOT EXISTS admin_schema_migrations(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())',
      );
      for (const file of fs
        .readdirSync(path.resolve('migrations'))
        .filter((f) => f.endsWith('.sql'))
        .sort()) {
        if (
          !(
            await db.query(
              'SELECT 1 FROM admin_schema_migrations WHERE name=$1',
              [file],
            )
          ).rowCount
        ) {
          await db.query(
            fs.readFileSync(path.join('migrations', file), 'utf8'),
          );
          await db.query(
            'INSERT INTO admin_schema_migrations(name) VALUES($1)',
            [file],
          );
        }
      }
      await db.query('UPDATE agent_environments SET name=$1 WHERE name<>$1', [
        settings.environment,
      ]);
      await db.query('COMMIT');
      console.log(settings.databaseName + ' migrations applied');
    } catch (error) {
      await db.query('ROLLBACK');
      throw error;
    } finally {
      await db.end();
    }
  } else if (command === 'export-config') {
    const destination = process.argv[3];
    if (!destination) throw new Error('需要输出文件路径（或传 - 输出到 stdout）');
    const extraArgs = process.argv.slice(4);
    const region = (parseFlag(extraArgs, '--region') || 'cn').trim().toLowerCase();
    const releaseFlag = parseFlag(extraArgs, '--release');
    const draft = extraArgs.includes('--draft');
    if (draft && releaseFlag)
      throw new Error('--draft 与 --release 不能同时使用');
    const db = new pg.Client({ connectionString: settings.databaseUrl });
    await db.connect();
    try {
      const row = draft
        ? (
            await db.query(
              "SELECT id,revision,bundle FROM agent_drafts WHERE state='working'",
            )
          ).rows[0]
        : releaseFlag
          ? (
              await db.query(
                'SELECT id,sequence,digest,bundle FROM agent_releases WHERE sequence=$1',
                [parseReleaseSequence(releaseFlag)],
              )
            ).rows[0]
          : (
              await db.query(
                'SELECT r.id,r.sequence,r.digest,r.bundle FROM agent_environments e JOIN agent_releases r ON r.id=e.release_id WHERE e.name=$1 AND e.region=$2',
                [settings.environment, region],
              )
            ).rows[0];
      if (!row)
        throw new Error(
          releaseFlag
            ? `未找到发布版本 ${releaseFlag}`
            : '没有可导出的配置',
        );
      const validation = await serverCall('validate', { bundle: row.bundle });
      if (!draft && row.digest !== validation.digest)
        throw new Error('发布摘要不匹配');
      const snapshot = {
        ...row,
        digest: validation.digest,
        kind: draft ? 'draft' : 'release',
        environment: settings.environment,
        region,
      };
      const serialized = JSON.stringify(snapshot, null, 2) + '\n';
      if (destination === '-') {
        process.stdout.write(serialized);
      } else {
        fs.mkdirSync(path.dirname(path.resolve(destination)), {
          recursive: true,
        });
        fs.writeFileSync(destination, serialized, {
          mode: 0o600,
          flag: 'wx',
        });
        console.log('Admin配置快照已导出：' + path.resolve(destination));
      }
    } finally {
      await db.end();
    }
  } else if (command === 'stage-promotion') {
    const source = process.argv[3];
    if (!source)
      throw new Error('需要待晋升快照路径（或传 - 从 stdin 读取）');
    const extraArgs = process.argv.slice(4);
    const region = (parseFlag(extraArgs, '--region') || 'cn').trim().toLowerCase();
    const replaceDraft = extraArgs.includes('--replace-draft');
    const raw =
      source === '-'
        ? fs.readFileSync(0, 'utf8')
        : fs.readFileSync(source, 'utf8');
    const snapshot = JSON.parse(raw);
    if (!snapshot.digest || !snapshot.bundle)
      throw new Error('需要包含 digest 与 bundle 的完整快照');
    const validation = await serverCall('validate', {
      bundle: snapshot.bundle,
    });
    if (validation.digest !== snapshot.digest) {
      throw new Error(
        `快照摘要不匹配：来源 ${snapshot.digest}，当前校验 ${validation.digest}`,
      );
    }
    const result = await transaction(async (client) => {
      const actor = await resolveAdminActor(client);
      return stagePromotion(client, {
        actorId: actor.id,
        environment: settings.environment,
        region,
        bundle: snapshot.bundle,
        validation,
        sourceSequence:
          typeof snapshot.sequence === 'number' ? snapshot.sequence : null,
        sourceReleaseId:
          typeof snapshot.id === 'string' ? snapshot.id : null,
        replaceDraft,
      });
    });
    await notifyDevApiReload();
    console.log(JSON.stringify(result));
  } else if (command === 'activate-promotion') {
    const extraArgs = process.argv.slice(3);
    const expectedDigest = parseFlag(extraArgs, '--digest');
    if (!expectedDigest) throw new Error('必须通过 --digest 指定要激活的摘要');
    const region = (parseFlag(extraArgs, '--region') || 'cn').trim().toLowerCase();
    const waitSeconds = Number(parseFlag(extraArgs, '--wait-seconds') ?? '90');
    const minInstances = Number(parseFlag(extraArgs, '--min-instances') ?? '1');
    const rollbackOnFail = extraArgs.includes('--rollback-on-fail');

    const draftRow = (
      await pool().query("SELECT bundle FROM agent_drafts WHERE state='working'")
    ).rows[0];
    let validation: any = null;
    if (draftRow) {
      validation = await serverCall('validate', { bundle: draftRow.bundle });
    } else {
      const activeRow = (
        await pool().query(
          'SELECT r.digest, r.bundle FROM agent_environments e JOIN agent_releases r ON r.id=e.release_id WHERE e.name=$1 AND e.region=$2',
          [settings.environment, region],
        )
      ).rows[0];
      if (activeRow?.digest === expectedDigest) {
        validation = await serverCall('validate', { bundle: activeRow.bundle });
      } else {
        throw new Error('没有可激活的已暂存工作草稿');
      }
    }

    let actorId = '';
    const activated = await transaction(async (client) => {
      const actor = await resolveAdminActor(client);
      actorId = actor.id;
      return activatePromotion(client, {
        actorId: actor.id,
        environment: settings.environment,
        region,
        expectedDigest,
        validation,
      });
    });
    await notifyDevApiReload();

    let acks = null;
    if (waitSeconds > 0) {
      acks = await waitForInstances(pool(), {
        region,
        targetReleaseId: activated.releaseId,
        targetDigest: activated.digest,
        minInstances: Number.isFinite(minInstances) ? minInstances : 1,
        waitSeconds: Number.isFinite(waitSeconds) ? waitSeconds : 90,
      });
      if (!acks.ok) {
        let rolledBack = false;
        if (
          rollbackOnFail &&
          activated.status === 'activated' &&
          activated.previousReleaseId
        ) {
          await transaction((client) =>
            rollbackPromotion(client, {
              actorId,
              environment: settings.environment,
              region,
              targetReleaseId: activated.previousReleaseId!,
              reason: `instance ack timeout/failure (loaded=${acks!.loaded.length}, pending=${acks!.pending.length}, failed=${acks!.failed.length})`,
            }),
          );
          rolledBack = true;
        }
        console.log(
          JSON.stringify({ ...activated, acks, rolledBack }),
        );
        throw new Error(
          `实例回执核验未通过（loaded=${acks.loaded.length}, pending=${acks.pending.length}, failed=${acks.failed.length}, rolledBack=${rolledBack}）`,
        );
      }
    }
    console.log(JSON.stringify({ ...activated, acks, rolledBack: false }));
  } else if (command === 'import-upgrade') {
    const source = process.argv[3];
    if (!source) throw new Error('需要升级后的完整快照路径（或传 - 从 stdin 读取）');
    const raw =
      source === '-'
        ? fs.readFileSync(0, 'utf8')
        : fs.readFileSync(source, 'utf8');
    const snapshot = JSON.parse(raw);
    if (
      !snapshot.migration_source ||
      !snapshot.bundle ||
      !snapshot.digest ||
      snapshot.kind !== 'draft'
    )
      throw new Error('需要含migration_source的待验证升级快照');
    if (snapshot.environment !== settings.environment)
      throw new Error('升级快照环境不匹配');
    const validation = await serverCall('validate', {
      bundle: snapshot.bundle,
    });
    if (validation.digest !== snapshot.digest)
      throw new Error('升级快照摘要不匹配');
    await transaction(async (client) => {
      const actor = (
        await client.query(
          "SELECT id FROM admin_users WHERE email=$1 AND role='admin' AND active",
          [process.env.ADMIN_INIT_EMAIL],
        )
      ).rows[0];
      if (!actor) throw new Error('ADMIN_INIT_EMAIL必须是有效管理员');
      await importConfigUpgrade(client, {
        source: snapshot.migration_source,
        bundle: snapshot.bundle,
        actorId: actor.id,
        environment: settings.environment,
      });
    });
    await notifyDevApiReload();
    console.log('升级已写入工作草稿，需重新校验并发布；调试可按需执行');
  } else if (command === 'import-config') {
    const source = process.argv[3];
    if (!source) throw new Error('需要Admin导出的快照路径');
    const snapshot = JSON.parse(fs.readFileSync(source, 'utf8'));
    if (!snapshot.id || !snapshot.digest || !snapshot.bundle)
      throw new Error('需要id/digest/bundle完整快照');
    const validation = await serverCall('validate', {
      bundle: snapshot.bundle,
    });
    if (validation.digest !== snapshot.digest)
      throw new Error('快照摘要不匹配');
    await transaction(async (client) => {
      const actor = (
        await client.query(
          "SELECT id FROM admin_users WHERE email=$1 AND role='admin' AND active",
          [process.env.ADMIN_INIT_EMAIL],
        )
      ).rows[0];
      if (!actor) throw new Error('ADMIN_INIT_EMAIL必须是有效管理员');
      const existing = (
        await client.query(
          'SELECT release_id FROM agent_environments WHERE name=$1',
          [settings.environment],
        )
      ).rows[0];
      if (existing.release_id)
        throw new Error('已有发布，初始化导入不会覆盖现有配置');
      const result = await workingDraft(client, {
        actorId: actor.id,
        bundle: snapshot.bundle,
        baseRelease: null,
      });
      if (!result.created) throw new Error('已有草稿，导入不会覆盖未发布修改');
    });
    console.log('配置已导入唯一草稿，需校验并发布后才生效');
  } else if (command === 'admin' || command === 'user') {
    const email = process.env.ADMIN_INIT_EMAIL?.toLowerCase(),
      password = process.env.ADMIN_INIT_PASSWORD,
      role =
        process.env.ADMIN_INIT_ROLE ||
        (command === 'admin' ? 'admin' : 'visitor');
    if (!['visitor', 'admin'].includes(role))
      throw new Error('角色必须为visitor或admin');
    if (!email || !password)
      throw new Error('请使用ADMIN_INIT_EMAIL和ADMIN_INIT_PASSWORD创建用户');
    const db = new pg.Client({ connectionString: settings.databaseUrl });
    await db.connect();
    try {
      await db.query(
        'INSERT INTO admin_users(id,email,password_hash,role) VALUES($1,$2,$3,$4)',
        [randomUUID(), email, passwordHash(password), role],
      );
      console.log(role + ' created');
    } finally {
      await db.end();
    }
  } else if (command === 'role') {
    const email = process.env.ADMIN_INIT_EMAIL?.toLowerCase(),
      role = process.env.ADMIN_INIT_ROLE;
    if (!email || !role || !['visitor', 'admin'].includes(role))
      throw new Error('需要ADMIN_INIT_EMAIL和合法ADMIN_INIT_ROLE');
    const db = new pg.Client({ connectionString: settings.databaseUrl });
    await db.connect();
    try {
      const result = await db.query(
        'UPDATE admin_users SET role=$1 WHERE email=$2 RETURNING id',
        [role, email],
      );
      if (!result.rowCount) throw new Error('用户不存在');
      console.log('user role updated');
    } finally {
      await db.end();
    }
  } else throw new Error('unknown setup command');
}
main()
  .catch((error: Error) => {
    console.error(error.message);
    process.exitCode = 1;
  })
  .finally(async () => {
    if (
      [
        'import-config',
        'import-upgrade',
        'stage-promotion',
        'activate-promotion',
      ].includes(process.argv[2])
    )
      await pool().end();
  });
