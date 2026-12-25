/** URL state for shareable list and detail pages. */
export function studioRoute(pathname: string) {
  let parts: string[];
  try {
    parts = pathname.split('/').filter(Boolean).map(decodeURIComponent);
  } catch {
    return { tab: 'missing', id: undefined };
  }
  if (
    parts[0] === 'evals' &&
    (parts.length === 1 ||
      (parts.length === 2 &&
        ['overview', 'experiments', 'production'].includes(parts[1])))
  )
    return { tab: 'evaluation', id: parts[1] || 'overview' };
  if (!parts.length) return { tab: 'flows', id: undefined };
  if (parts.length === 4 && parts[0] === 'workflows' && parts[2] === 'nodes')
    return { tab: 'flow-node-detail', id: parts[1], nodeId: parts[3] };
  if (parts.length === 1) {
    return {
      tab:
        (
          {
            agents: 'agents',
            tools: 'tools',
            workflows: 'flows',
            drafts: 'config',
            runs: 'runs',
            releases: 'releases',
          } as Record<string, string>
        )[parts[0]] || 'missing',
      id: undefined,
    };
  }
  if (parts.length === 2)
    return {
      tab:
        (
          {
            agents: 'agent-detail',
            tools: 'tool-detail',
            workflows: 'flow-detail',
            drafts: 'config',
            releases: 'release-detail',
          } as Record<string, string>
        )[parts[0]] || 'missing',
      id: parts[1],
    };
  return { tab: 'missing', id: undefined };
}
export const studioPaths: Record<string, string> = {
  evaluation: '/evals/overview',
  agents: '/agents',
  tools: '/tools',
  flows: '/workflows',
  config: '/drafts',
  runs: '/runs',
  releases: '/releases',
};
