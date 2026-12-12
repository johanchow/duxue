export const bridgeEvents = [
  'mathstage:ready',
  'mathstage:size',
  'mathstage:heartbeat',
  'mathstage:error',
  'mathstage:selected',
] as const;

export type StageSelection = {
  selector: string;
  tag: string;
  textExcerpt: string;
  htmlExcerpt: string;
};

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
    selector: typeof row.selector === 'string' ? row.selector : undefined,
    tag: typeof row.tag === 'string' ? row.tag : undefined,
    textExcerpt:
      typeof row.textExcerpt === 'string' ? row.textExcerpt : undefined,
    htmlExcerpt:
      typeof row.htmlExcerpt === 'string' ? row.htmlExcerpt : undefined,
  };
}
