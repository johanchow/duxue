export const bridgeEvents = [
  'mathstage:ready',
  'mathstage:size',
  'mathstage:heartbeat',
  'mathstage:error',
] as const;
export function stageEvent(value: unknown) {
  if (!value || typeof value !== 'object') return;
  const row = value as Record<string, unknown>;
  const type = bridgeEvents.find((kind) => kind === row.type);
  if (!type) return;
  return {
    type,
    height:
      typeof row.height === 'number' && Number.isFinite(row.height)
        ? row.height
        : undefined,
    message: typeof row.message === 'string' ? row.message : undefined,
  };
}
