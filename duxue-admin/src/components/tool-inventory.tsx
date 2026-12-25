'use client';
import { useState } from 'react';
import type { Json } from '../lib/workflow-graph';

function ToolRuns({ tool }: { tool: string }) {
  const [result, setResult] = useState<Json>();
  const [loading, setLoading] = useState(false);
  async function load() {
    setLoading(true);
    try {
      const response = await fetch(
        '/api/evaluation/tool-runs?' + new URLSearchParams({ tool }),
        { cache: 'no-store' },
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '加载失败');
      setResult(data);
    } catch (error) {
      setResult({ error: (error as Error).message });
    } finally {
      setLoading(false);
    }
  }
  return (
    <section>
      <div className="section-head">
        <h2>运行记录</h2>
        <button className="secondary" disabled={loading} onClick={load}>
          {loading ? '查询中…' : '查询 Langfuse'}
        </button>
      </div>
      <p className="muted">
        从当前环境近 7 天最多 50 条工具调用样本中筛选。仅含经过 ToolExecutor
        的调用，可能跨多个配置版本。
      </p>
      {result?.error && <p role="alert">{result.error}</p>}
      {result?.runs && (
        <>
          <p>
            {result.environment} · 匹配 {result.runs.length} 条
          </p>
          {!!result.runs.length && (
            <div className="table-scroll">
              <table className="inventory-table">
                <thead>
                  <tr>
                    <th>开始时间</th>
                    <th>耗时</th>
                    <th>状态</th>
                    <th>Trace ID</th>
                  </tr>
                </thead>
                <tbody>
                  {result.runs.map((run: Json) => (
                    <tr key={run.id}>
                      <td>{new Date(run.startTime).toLocaleString('zh-CN')}</td>
                      <td>
                        {run.endTime
                          ? Date.parse(run.endTime) -
                            Date.parse(run.startTime) +
                            ' ms'
                          : '—'}
                      </td>
                      <td>
                        {run.status} {run.errorCode}
                      </td>
                      <td>
                        <code>{run.traceId}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function ToolInventory({
  catalog,
  id,
  navigate,
}: {
  catalog: Json;
  id?: string;
  navigate: (path: string) => void;
}) {
  const tools: Json[] = catalog.runtime_tools || [];
  const selected = tools.find((t) => t.id === id);
  if (!tools.length)
    return (
      <p className="notice">
        当前快照没有可验证的工具注册表，请检查执行器版本与配置兼容性。
      </p>
    );
  if (!id)
    return (
      <section>
        <h2>
          工具列表 <span className="badge">{tools.length} 项</span>
        </h2>
        {['专业流程', '原子工具'].map((label, index) => (
          <div key={label}>
            <h3>{label}</h3>
            <div className="table-scroll">
              <table className="inventory-table" aria-label={label}>
                <thead>
                  <tr>
                    <th>工具</th>
                    <th>用途</th>
                    <th>权限</th>
                    <th>超时上限</th>
                  </tr>
                </thead>
                <tbody>
                  {tools
                    .filter((t) => Boolean(t.workflow) === (index === 0))
                    .map((t) => (
                      <tr key={t.id}>
                        <td>
                          <button
                            className="secondary btn-sm"
                            onClick={() =>
                              navigate('/tools/' + encodeURIComponent(t.id))
                            }
                          >
                            {t.id}
                          </button>
                        </td>
                        <td>{t.description}</td>
                        <td>{t.access === 'command' ? '写入' : '读取'}</td>
                        <td>{t.timeout_ms} ms</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </section>
    );
  if (!selected) return <p className="notice">当前快照未注册此工具。</p>;
  const flow = catalog.workflows[selected.workflow];
  const refs = new Set((flow?.nodes || []).map((node: Json) => node.ref));
  const slots = (Object.values(catalog.definitions) as Json[]).filter(
    (unit) => refs.has(unit.id) && unit.models?.length,
  );
  const draft = catalog.source_draft?.id;
  const query = draft ? '?draft=' + encodeURIComponent(draft) : '';
  return (
    <>
      <section>
        <div className="section-head">
          <h2>{selected.workflow ? '专业流程' : '原子工具'}</h2>
          <button className="secondary" onClick={() => navigate('/tools')}>
            返回工具列表
          </button>
        </div>
        <p>{selected.description}</p>
        <p>
          代码入口{' '}
          <code style={{ overflowWrap: 'anywhere' }}>{selected.handler}</code>
        </p>
        <p>
          角色上限 {selected.allowed_roles.join(' · ')}　超时上限{' '}
          {selected.timeout_ms} ms
        </p>
        <p>关联 Skill {selected.skills.join(' · ') || '无显式绑定'}</p>
        {selected.model_setting && (
          <p>
            服务端模型配置 <code>{selected.model_setting}</code>
          </p>
        )}
        <details>
          <summary>输入与输出契约</summary>
          <pre>
            {JSON.stringify(
              { input: selected.input_schema, output: selected.output_schema },
              null,
              2,
            )}
          </pre>
        </details>
      </section>
      {selected.workflow && (
        <section>
          <div className="section-head">
            <h2>关联流程与模型</h2>
            {flow && (
              <button
                onClick={() =>
                  navigate('/workflows/' + encodeURIComponent(flow.id) + query)
                }
              >
                查看流程与策略
              </button>
            )}
          </div>
          {selected.id === 'problem.solve_and_verify' && (
            <p>
              成人默认核验入口按 T2
              求解。关联图展示完整分档策略，具体调用以实际路径为准。
            </p>
          )}
          {!flow && <p>当前快照缺少关联流程 {selected.workflow}</p>}
          {slots.map((unit) => (
            <p key={unit.id}>
              <button
                className="secondary btn-sm"
                onClick={() =>
                  navigate('/agents/' + encodeURIComponent(unit.id) + query)
                }
              >
                {unit.id}
              </button>{' '}
              {unit.models.map((m: Json) => m.name).join(' · ')}
            </p>
          ))}
        </section>
      )}
      <ToolRuns tool={id} />
    </>
  );
}
