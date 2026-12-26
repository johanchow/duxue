import type { Json } from './workflow-graph';

/** Project only the selected, server-validated snapshot. Never borrow live slots for a replay. */
export function solveSlots(catalog: Json) {
  const id = 'tutoring-blueprint';
  if (!catalog.code_workflows?.includes(id)) return [];
  const nodes: Json[] = catalog.workflows?.[id]?.nodes ?? [];
  const roles: Record<string, string> = {
    extract: '题面与分档',
    reread: '条件复读',
    ordinary: 'T1 · 单路求解',
    backup: 'T1 · 核验矛盾时备选',
    primary: 'T2 · 并行主路',
    alternative: 'T2 · 并行第二路',
  };
  return nodes.flatMap((node) => {
    const role = roles[node.id.slice(id.length + 1)];
    if (!role || !node.ref) return [];
    const models: Json[] = catalog.definitions?.[node.ref]?.models ?? [];
    return [{ role, node, models }];
  });
}
