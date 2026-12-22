import { randomUUID } from 'node:crypto';
import type { PoolClient } from 'pg';
import { audit } from './db';
import { upgradedWorkflowBaseline } from './config-upgrade';

export type ValidationPayload = {
  valid: boolean;
  runtime_ready: boolean;
  runtime_errors?: string[];
  contract_drift?: Array<{ message?: string }>;
  digest: string;
  compatibility?: string;
};

export type StagePromotionInput = {
  actorId: string;
  environment: string;
  region: string;
  bundle: unknown;
  validation: ValidationPayload;
  sourceSequence?: number | null;
  sourceReleaseId?: string | null;
  replaceDraft?: boolean;
};

export type StagePromotionResult =
  | {
      status: 'already_active';
      releaseId: string;
      sequence: number;
      digest: string;
      region: string;
    }
  | {
      status: 'already_staged';
      draftId: string;
      revision: number;
      digest: string;
      region: string;
      previousReleaseId: string | null;
      previousSequence: number | null;
      previousGeneration: number;
    }
  | {
      status: 'staged';
      draftId: string;
      revision: number;
      digest: string;
      region: string;
      previousReleaseId: string | null;
      previousSequence: number | null;
      previousGeneration: number;
    };

export type ActivatePromotionInput = {
  actorId: string;
  environment: string;
  region: string;
  expectedDigest: string;
  validation: ValidationPayload;
};

export type ActivatePromotionResult =
  | {
      status: 'already_active';
      releaseId: string;
      sequence: number;
      digest: string;
      generation: number;
      region: string;
      previousReleaseId: string | null;
      previousGeneration: number;
    }
  | {
      status: 'activated';
      releaseId: string;
      sequence: number;
      digest: string;
      generation: number;
      region: string;
      previousReleaseId: string | null;
      previousGeneration: number;
    };

export type RollbackPromotionInput = {
  actorId: string;
  environment: string;
  region: string;
  targetReleaseId: string;
  reason: string;
};

export type InstanceAckRow = {
  instance_id: string;
  region: string;
  release_id: string | null;
  digest: string | null;
  status: string;
  error: string | null;
  last_seen: string;
};

export type WaitInstancesResult = {
  ok: boolean;
  loaded: InstanceAckRow[];
  pending: InstanceAckRow[];
  failed: InstanceAckRow[];
};

export function assertValidationReady(validation: ValidationPayload): void {
  if (!validation?.valid) {
    throw new Error('配置校验未通过，拒绝暂存或发布');
  }
  if (!validation.runtime_ready) {
    const reasons = (validation.runtime_errors || []).join('; ') || 'unknown';
    throw new Error(`运行协议未就绪：${reasons}`);
  }
  const drifts = validation.contract_drift || [];
  if (drifts.length > 0) {
    const summary = drifts
      .map((item) => item?.message || 'contract_drift')
      .slice(0, 3)
      .join('; ');
    throw new Error(`存在契约漂移（${drifts.length} 项）：${summary}`);
  }
}

/**
 * Stage a validated bundle into the environment's single working draft without
 * changing the active release pointer. Safe to run while old Server instances
 * are still online.
 */
export async function stagePromotion(
  client: Pick<PoolClient, 'query'>,
  input: StagePromotionInput,
): Promise<StagePromotionResult> {
  assertValidationReady(input.validation);

  await client.query(
    "SELECT pg_advisory_xact_lock(hashtext('agent-working-draft'))",
  );

  const envRow = (
    await client.query(
      'SELECT e.generation, e.release_id, r.sequence, r.digest, r.bundle ' +
        'FROM agent_environments e LEFT JOIN agent_releases r ON r.id=e.release_id ' +
        'WHERE e.name=$1 AND e.region=$2 FOR UPDATE OF e',
      [input.environment, input.region],
    )
  ).rows[0];
  if (!envRow) {
    throw new Error(`未配置区域发布指针：${input.environment}/${input.region}`);
  }

  if (envRow.release_id && envRow.digest === input.validation.digest) {
    return {
      status: 'already_active',
      releaseId: envRow.release_id,
      sequence: Number(envRow.sequence),
      digest: envRow.digest,
      region: input.region,
    };
  }

  const existingDraft = (
    await client.query(
      "SELECT * FROM agent_drafts WHERE state='working' FOR UPDATE",
    )
  ).rows[0];

  if (existingDraft) {
    const existingDigest = existingDraft.validation?.digest;
    if (
      existingDigest === input.validation.digest &&
      existingDraft.base_release_id === (envRow.release_id ?? null)
    ) {
      return {
        status: 'already_staged',
        draftId: existingDraft.id,
        revision: Number(existingDraft.revision),
        digest: input.validation.digest,
        region: input.region,
        previousReleaseId: envRow.release_id ?? null,
        previousSequence:
          envRow.sequence != null ? Number(envRow.sequence) : null,
        previousGeneration: Number(envRow.generation),
      };
    }
    if (!input.replaceDraft) {
      throw new Error(
        `目标环境已存在未发布工作草稿（id=${existingDraft.id}, rev=${existingDraft.revision}），请先处理或显式传入 --replace-draft`,
      );
    }
  }

  const baseBundle = envRow.bundle
    ? upgradedWorkflowBaseline(envRow.bundle, input.bundle)
    : input.bundle;
  const title = input.sourceSequence
    ? `晋升候选（来源 R${input.sourceSequence}）`
    : '晋升候选配置';

  let savedDraft: { id: string; revision: number };
  if (existingDraft) {
    savedDraft = (
      await client.query(
        'UPDATE agent_drafts SET title=$1, bundle=$2, base_bundle=$3, base_release_id=$4, ' +
          'validation=$5, revision=revision+1, updated_at=now() WHERE id=$6 RETURNING id, revision',
        [
          title,
          input.bundle,
          baseBundle,
          envRow.release_id ?? null,
          input.validation,
          existingDraft.id,
        ],
      )
    ).rows[0];
  } else {
    const id = randomUUID();
    savedDraft = (
      await client.query(
        "INSERT INTO agent_drafts(id, title, bundle, base_bundle, base_release_id, validation, created_by, state) " +
          "VALUES($1, $2, $3, $4, $5, $6, $7, 'working') RETURNING id, revision",
        [
          id,
          title,
          input.bundle,
          baseBundle,
          envRow.release_id ?? null,
          input.validation,
          input.actorId,
        ],
      )
    ).rows[0];
  }

  await audit(client, input.actorId, 'promotion.stage', savedDraft.id, {
    region: input.region,
    digest: input.validation.digest,
    revision: savedDraft.revision,
    source_sequence: input.sourceSequence ?? null,
    source_release_id: input.sourceReleaseId ?? null,
    previous_release_id: envRow.release_id ?? null,
  });

  return {
    status: 'staged',
    draftId: savedDraft.id,
    revision: Number(savedDraft.revision),
    digest: input.validation.digest,
    region: input.region,
    previousReleaseId: envRow.release_id ?? null,
    previousSequence: envRow.sequence != null ? Number(envRow.sequence) : null,
    previousGeneration: Number(envRow.generation),
  };
}

/**
 * Atomically publish the staged working draft as an immutable release and
 * switch the (environment, region) pointer. Guarded by expectedDigest and
 * base_release_id so concurrent changes are never overwritten.
 */
export async function activatePromotion(
  client: Pick<PoolClient, 'query'>,
  input: ActivatePromotionInput,
): Promise<ActivatePromotionResult> {
  assertValidationReady(input.validation);
  if (input.validation.digest !== input.expectedDigest) {
    throw new Error(
      `草稿摘要不匹配：期望 ${input.expectedDigest}，实际 ${input.validation.digest}`,
    );
  }

  await client.query(
    "SELECT pg_advisory_xact_lock(hashtext('agent-working-draft'))",
  );

  const envRow = (
    await client.query(
      'SELECT e.generation, e.release_id, r.sequence, r.digest ' +
        'FROM agent_environments e LEFT JOIN agent_releases r ON r.id=e.release_id ' +
        'WHERE e.name=$1 AND e.region=$2 FOR UPDATE OF e',
      [input.environment, input.region],
    )
  ).rows[0];
  if (!envRow) {
    throw new Error(`未配置区域发布指针：${input.environment}/${input.region}`);
  }

  if (envRow.release_id && envRow.digest === input.expectedDigest) {
    return {
      status: 'already_active',
      releaseId: envRow.release_id,
      sequence: Number(envRow.sequence),
      digest: envRow.digest,
      generation: Number(envRow.generation),
      region: input.region,
      previousReleaseId: envRow.release_id,
      previousGeneration: Number(envRow.generation),
    };
  }

  const draft = (
    await client.query(
      "SELECT * FROM agent_drafts WHERE state='working' FOR UPDATE",
    )
  ).rows[0];
  if (!draft) {
    throw new Error('没有可激活的已暂存工作草稿');
  }
  if ((draft.base_release_id ?? null) !== (envRow.release_id ?? null)) {
    throw new Error(
      '当前发布指针已变化，草稿基线已过期，请重新执行 stage-promotion',
    );
  }

  const releaseId = randomUUID();
  await client.query(
    'INSERT INTO agent_releases(id, draft_id, revision, digest, bundle, validation, debug_run_id, created_by) ' +
      'VALUES($1, $2, $3, $4, $5, $6, NULL, $7) ON CONFLICT(draft_id, revision, digest) DO NOTHING',
    [
      releaseId,
      draft.id,
      draft.revision,
      input.validation.digest,
      draft.bundle,
      input.validation,
      input.actorId,
    ],
  );
  const releaseRow = (
    await client.query(
      'SELECT id, sequence, digest FROM agent_releases WHERE draft_id=$1 AND revision=$2 AND digest=$3',
      [draft.id, draft.revision, input.validation.digest],
    )
  ).rows[0];

  const updatedEnv = (
    await client.query(
      'UPDATE agent_environments SET release_id=$1, generation=generation+1, updated_at=now() ' +
        'WHERE name=$2 AND region=$3 RETURNING generation',
      [releaseRow.id, input.environment, input.region],
    )
  ).rows[0];

  await client.query(
    "UPDATE agent_drafts SET state='published', validation=$1, updated_at=now() WHERE id=$2",
    [input.validation, draft.id],
  );

  await audit(client, input.actorId, 'promotion.activate', releaseRow.id, {
    region: input.region,
    draft_id: draft.id,
    revision: draft.revision,
    sequence: releaseRow.sequence,
    digest: releaseRow.digest,
    previous_release_id: envRow.release_id ?? null,
  });

  return {
    status: 'activated',
    releaseId: releaseRow.id,
    sequence: Number(releaseRow.sequence),
    digest: releaseRow.digest,
    generation: Number(updatedEnv.generation),
    region: input.region,
    previousReleaseId: envRow.release_id ?? null,
    previousGeneration: Number(envRow.generation),
  };
}

/**
 * Roll back the (environment, region) pointer to a known previous release ID.
 */
export async function rollbackPromotion(
  client: Pick<PoolClient, 'query'>,
  input: RollbackPromotionInput,
): Promise<{ releaseId: string; generation: number }> {
  await client.query(
    "SELECT pg_advisory_xact_lock(hashtext('agent-working-draft'))",
  );
  const target = (
    await client.query('SELECT id, sequence, digest FROM agent_releases WHERE id=$1', [
      input.targetReleaseId,
    ])
  ).rows[0];
  if (!target) {
    throw new Error(`回滚目标版本不存在：${input.targetReleaseId}`);
  }
  const updated = (
    await client.query(
      'UPDATE agent_environments SET release_id=$1, generation=generation+1, updated_at=now() ' +
        'WHERE name=$2 AND region=$3 RETURNING generation',
      [target.id, input.environment, input.region],
    )
  ).rows[0];
  if (!updated) {
    throw new Error(`未配置区域发布指针：${input.environment}/${input.region}`);
  }
  await audit(client, input.actorId, 'promotion.rollback', target.id, {
    region: input.region,
    sequence: target.sequence,
    digest: target.digest,
    reason: input.reason,
  });
  return { releaseId: target.id, generation: Number(updated.generation) };
}

/**
 * Inspect online instances (seen within last 90s) for a region and verify all
 * of them have loaded the target release & digest.
 */
export async function inspectInstanceAcks(
  client: Pick<PoolClient, 'query'>,
  input: {
    region: string;
    targetReleaseId: string;
    targetDigest: string;
    minInstances: number;
  },
): Promise<WaitInstancesResult> {
  const rows: InstanceAckRow[] = (
    await client.query(
      "SELECT instance_id, region, release_id, digest, status, error, last_seen::text " +
        "FROM agent_server_instances " +
        "WHERE region=$1 AND last_seen >= now() - interval '90 seconds' " +
        'ORDER BY instance_id',
      [input.region],
    )
  ).rows;

  const loaded: InstanceAckRow[] = [];
  const pending: InstanceAckRow[] = [];
  const failed: InstanceAckRow[] = [];

  for (const row of rows) {
    if (
      row.release_id === input.targetReleaseId &&
      row.digest === input.targetDigest &&
      row.status === 'loaded'
    ) {
      loaded.push(row);
    } else if (row.status === 'failed') {
      failed.push(row);
    } else {
      pending.push(row);
    }
  }

  const ok =
    rows.length >= input.minInstances &&
    failed.length === 0 &&
    pending.length === 0;
  return { ok, loaded, pending, failed };
}

export async function waitForInstances(
  queryable: Pick<PoolClient, 'query'>,
  input: {
    region: string;
    targetReleaseId: string;
    targetDigest: string;
    minInstances: number;
    waitSeconds: number;
    pollIntervalMs?: number;
  },
): Promise<WaitInstancesResult> {
  const deadline = Date.now() + Math.max(0, input.waitSeconds) * 1000;
  const interval = Math.max(200, input.pollIntervalMs ?? 3000);
  let last = await inspectInstanceAcks(queryable, input);
  while (!last.ok && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, interval));
    last = await inspectInstanceAcks(queryable, input);
  }
  return last;
}
