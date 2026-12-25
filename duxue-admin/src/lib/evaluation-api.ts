import { langfuse } from './langfuse';
import { experimentIdentity } from './evaluation-model';
import { pool } from './db';
import { compareBatches } from './evaluation-batches';
export async function evaluationResponse(request: Request, parts: string[]) {
  if (request.method !== 'GET')
    return Response.json({ error: '评测接口仅支持读取' }, { status: 405 });
  const page = parts[1];
  if (
    parts.length !== 2 ||
    ![
      'overview',
      'experiments',
      'production',
      'batches',
      'batch',
      'evidence',
      'trace',
      'tool-runs',
    ].includes(page)
  )
    return Response.json({ error: '页面不存在' }, { status: 404 });
  const params = new URL(request.url).searchParams,
    days = Number(params.get('days') || 7);
  if (
    !(
      ['experiments', 'batches', 'batch', 'evidence'].includes(page)
        ? [7, 30, 90]
        : [7, 30]
    ).includes(days)
  )
    return Response.json(
      { error: '指标支持7/30天，实验列表另支持90天' },
      { status: 400 },
    );
  try {
    const lf = langfuse(),
      common = {
        links: lf.links(),
        environment: lf.settings.environment,
        projectId: lf.settings.projectId,
        updatedAt: new Date().toISOString(),
        days,
      };
    if (page === 'tool-runs') {
      const tool = params.get('tool') || '';
      if (!/^[a-z][a-z0-9_.-]{1,119}$/.test(tool))
        return Response.json({ error: '工具 ID 无效' }, { status: 400 });
      return Response.json({ ...common, runs: await lf.toolRuns(tool) });
    }
    if (page === 'trace') {
      const trace = params.get('trace') || '',
        date = params.get('date') || '';
      if (
        !/^[a-f0-9]{32}$/i.test(trace) ||
        !/^\d{4}-\d{2}-\d{2}$/.test(date) ||
        !Number.isFinite(Date.parse(date)) ||
        new Date(date).toISOString().slice(0, 10) !== date
      )
        return Response.json(
          { error: '请输入32位Trace ID及有效日期' },
          { status: 400 },
        );
      return Response.json({
        ...common,
        ...(await lf.traceEvidence(trace, date)),
      });
    }
    if (page === 'batches')
      return Response.json({ ...common, batches: await lf.batches(days) });
    if (page === 'batch' || page === 'evidence') {
      const run = params.get('run');
      if (!run) return Response.json({ error: '请选择批次' }, { status: 400 });
      if (page === 'evidence') {
        const item = params.get('item');
        if (!item)
          return Response.json({ error: '请选择用例' }, { status: 400 });
        return Response.json({
          ...common,
          ...(await lf.evidence(run, item, days)),
        });
      }
      const batch = await lf.batch(run, days);
      const baselineId = params.get('baseline');
      const baselineBatch = baselineId ? await lf.batch(baselineId, days) : null;
      const comparison = baselineBatch
        ? compareBatches(batch, baselineBatch)
        : null;
      return Response.json({
        ...common,
        batch,
        baseline: baselineBatch
          ? {
              id: baselineBatch.id,
              counts: baselineBatch.counts,
              datasets: baselineBatch.datasets,
              components: baselineBatch.components,
              scoreStats: baselineBatch.scoreStats,
              total: baselineBatch.cases.length,
            }
          : null,
        comparison,
      });
    }
    if (page === 'production') {
      const [current, baselineResult] = await Promise.all([
        lf.summary('production', days),
        lf
          .summary('production', days, undefined, true)
          .then((value) => ({ value, error: null }))
          .catch((e: Error) => ({ value: null, error: e.message })),
      ]);
      return Response.json({
        ...common,
        current,
        baseline: baselineResult.value,
        warning: baselineResult.error
          ? `基线不可用：${baselineResult.error}；请检查 Langfuse 历史数据访问范围。`
          : null,
      });
    }
    if (page === 'overview') {
      const rawBatches = await lf.batches(days);
      const batches = await Promise.all(
        rawBatches.map(async (b: any) => {
          const releases = b.configDigest
            ? (
                await pool().query(
                  'SELECT id,sequence FROM agent_releases WHERE digest=$1 ORDER BY sequence DESC LIMIT 10',
                  [b.configDigest],
                )
              ).rows
            : [];
          const drafts = b.configDigest
            ? (
                await pool().query(
                  "SELECT id,title,revision FROM agent_drafts WHERE state='working' AND validation->>'digest'=$1",
                  [b.configDigest],
                )
              ).rows
            : [];
          return {
            ...b,
            releases,
            drafts,
          };
        }),
      );
      const currentId = params.get('current') || batches[0]?.id || '',
        baselineId = params.get('baseline') || '';
      if (
        [currentId, baselineId].some(
          (id) => id && !batches.some((b: any) => b.id === id),
        )
      )
        return Response.json(
          { error: '所选批次不在当前列表中，请调整时间范围或选择批次' },
          { status: 400 },
        );
      const [currentOverview, baselineOverview] = await Promise.all([
        currentId ? lf.batchOverview(currentId, days) : null,
        baselineId ? lf.batchOverview(baselineId, days) : null,
      ]);
      const currentBatch =
          batches.find((b: any) => b.id === currentId) || null,
        baselineBatch =
          batches.find((b: any) => b.id === baselineId) || null;
      return Response.json({
        ...common,
        batches,
        currentId,
        baselineId: baselineId || null,
        currentBatch,
        baselineBatch,
        current: currentOverview?.summary || null,
        baseline: baselineOverview?.summary || null,
        datasets: currentOverview?.datasets || [],
        baselineDatasets: baselineOverview?.datasets || [],
      });
    }
    const result = await lf.experiments({
      days,
      cursor: params.get('cursor') || undefined,
    });
    const experiments = await Promise.all(
      result.data.map(async (e: any) => {
        const identity = experimentIdentity(e.metadata);
        const releases = identity.configDigest
          ? (
              await pool().query(
                'SELECT id,sequence FROM agent_releases WHERE digest=$1 ORDER BY sequence DESC LIMIT 10',
                [identity.configDigest],
              )
            ).rows
          : [];
        const drafts = identity.configDigest
          ? (
              await pool().query(
                "SELECT id,title,revision FROM agent_drafts WHERE state='working' AND validation->>'digest'=$1",
                [identity.configDigest],
              )
            ).rows
          : [];
        return {
          drafts,
          id: e.id,
          name: e.name,
          startTime: e.startTime,
          itemCount: e.itemCount,
          datasetId: e.datasetId,
          identity,
          releases,
        };
      }),
    );
    if (page === 'experiments')
      return Response.json({
        ...common,
        experiments,
        cursor: result.meta?.cursor || null,
      });
    const currentId = params.get('current') || experiments[0]?.id,
      baselineId = params.get('baseline');
    // Only compare experiments in the selected result window; never silently substitute an ID.
    if (
      [currentId, baselineId].some(
        (id) => id && !experiments.some((e: any) => e.id === id),
      )
    )
      return Response.json(
        { error: '所选实验不在当前列表中，请调整时间范围或选择实验' },
        { status: 400 },
      );
    const [current, baseline] = await Promise.all([
      currentId ? lf.summary('experiment', days, currentId) : null,
      baselineId ? lf.summary('experiment', days, baselineId) : null,
    ]);
    return Response.json({
      ...common,
      experiments,
      currentId,
      baselineId,
      current,
      baseline,
    });
  } catch (e) {
    return Response.json({ error: (e as Error).message }, { status: 502 });
  }
}
