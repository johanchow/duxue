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
  anchorId?: string;
  blockId?: string;
  anchorKind?: string;
};

export type LocalizedDiffMeta = {
  op: string;
  anchor_id: string;
  block_id?: string;
  kind?: string;
  old_text?: string;
  new_text?: string;
  old_formula?: string;
  new_formula?: string;
  touched_blocks?: string[];
  total_blocks?: number;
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
    anchorId:
      typeof row.anchorId === 'string' && row.anchorId ? row.anchorId : undefined,
    blockId:
      typeof row.blockId === 'string' && row.blockId ? row.blockId : undefined,
    anchorKind:
      typeof row.anchorKind === 'string' && row.anchorKind
        ? row.anchorKind
        : undefined,
  };
}
