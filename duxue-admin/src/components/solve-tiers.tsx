'use client';

type Policy = Record<string, Record<string, string | boolean | number>>;
const rows = [
  ['T0', '直接引导', '同步 · 无求解支路'],
  ['T1', '标准题', '单路核验 · 失败或矛盾时可备用'],
  ['T2', '复杂题', '异步 · 双路并行核验'],
];

export function SolveTiers({
  policy,
  change,
}: {
  policy: Policy;
  change?: (next: Policy) => void;
}) {
  return (
    <section>
      <h2>解题策略矩阵</h2>
      <p>
        分档决定执行方式。每次调用还受模型超时和本轮剩余时间限制。模型与提示词在下方对应节点编辑。
      </p>
      <table>
        <thead>
          <tr>
            {[
              '档位',
              '执行方式',
              '前台推理',
              '前台秒数',
              '求解推理',
              '单路秒数',
              '备用模型',
            ].map((label) => (
              <th key={label}>{label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([tier, title, route]) => {
            const row = policy[tier];
            const update = (key: string, value: number | boolean | string) =>
              change?.({ ...policy, [tier]: { ...row, [key]: value } });
            const effort = (key: string, choices: string[]) => (
              <select
                aria-label={tier + ' ' + key}
                disabled={!change}
                value={String(row[key])}
                onChange={(e) => update(key, e.target.value)}
              >
                {choices.map((item) => (
                  <option key={item} value={item}>
                    {item === 'model' ? '跟随模型' : item}
                  </option>
                ))}
              </select>
            );
            const seconds = (key: string, max: number) => (
              <input
                aria-label={tier + ' ' + key}
                type="number"
                min={2}
                max={max}
                disabled={!change}
                value={Number(row[key])}
                onChange={(e) => update(key, Number(e.target.value))}
              />
            );
            return (
              <tr key={tier}>
                <th>
                  {tier} · {title}
                </th>
                <td>{route}</td>
                <td>{effort('foreground', ['off', 'low', 'medium'])}</td>
                <td>{seconds('foreground_seconds', 55)}</td>
                <td>
                  {tier === 'T0'
                    ? '—'
                    : effort('reasoning', [
                        'model',
                        'off',
                        'low',
                        'medium',
                        'high',
                      ])}
                </td>
                <td>{tier === 'T0' ? '—' : seconds('route_seconds', 180)}</td>
                <td>
                  {tier === 'T1' ? (
                    <input
                      aria-label="T1 允许备用模型"
                      type="checkbox"
                      disabled={!change}
                      checked={!!row.allow_backup}
                      onChange={(e) => update('allow_backup', e.target.checked)}
                    />
                  ) : (
                    '—'
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
