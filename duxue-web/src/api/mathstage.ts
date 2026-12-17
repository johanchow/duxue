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

// A fresh MessagePort binds a response to exactly one request and frame.
// No global message listener, transcript, geometry or author-provided strings.
export type StageValues = Record<string, number>;
export type StageReader = {
  id: string;
  version: number;
  read: () => Promise<StageValues | undefined>;
};
export type StageReaderRef = { current: StageReader | null };

export function stageParameters(value: unknown): StageValues | undefined {
  if (!value || typeof value !== 'object') return;
  const { version, parameters } = value as Record<string, unknown>;
  if (version !== 1 || !parameters || typeof parameters !== 'object' || Array.isArray(parameters)) return;
  const entries = Object.entries(parameters);
  if (!entries.length || entries.length > 16 || entries.some(([name, n]) =>
    !/^[a-zA-Z][a-zA-Z0-9_]{0,39}$/.test(name) || typeof n !== 'number' || !Number.isFinite(n) || Math.abs(n) > 1e12)) return;
  return Object.fromEntries(entries);
}

export function readStageParameters(frame: Window, timeoutMs = 250): Promise<StageValues | undefined> {
  return new Promise(resolve => {
    const { port1, port2 } = new MessageChannel();
    const finish = (value?: unknown) => {
      clearTimeout(timer);
      port1.close();
      resolve(stageParameters(value));
    };
    const timer = setTimeout(finish, timeoutMs);
    port1.onmessage = event => finish(event.data);
    port1.onmessageerror = () => finish();
    try {
      frame.postMessage({ type: 'mathstage:read' }, '*', [port2]);
    } catch {
      port2.close();
      finish();
    }
  });
}
