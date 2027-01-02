export const bridgeEvents = [
  'mathstage:ready',
  'mathstage:size',
  'mathstage:heartbeat',
  'mathstage:error',
  'mathstage:selected',
  'mathstage:interaction',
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
export type TeachingPlan = {
  questions: Record<string, { text: string; wait: boolean }[]>;
  intro: string;
  guides?: string[];
};
export type Step = { subquestionId: string; currentStep: number };
export type StageValues = {
  view?: 'walkthrough';
  subquestion_id?: string;
  current_step?: number;
  progress?: number;
  parameters: Record<string, number>;
  observations?: Record<string, number | null>;
};
export type StageReader = {
  id: string;
  version: number;
  read: () => Promise<StageValues | undefined>;
};
export type StageReaderRef = { current: StageReader | null };

export function stageParameters(value: unknown): StageValues | undefined {
  if (!value || typeof value !== 'object') return;
  const { version, parameters, observations } = value as Record<string, unknown>;
  if (version !== 1 && version !== 2) return;
  function valid(map: unknown, nullable: boolean): boolean {
    if (!map || typeof map !== 'object' || Array.isArray(map)) return false;
    const entries = Object.entries(map);
    return entries.length <= 16 && entries.every(([name, n]) =>
      /^[a-zA-Z][a-zA-Z0-9_]{0,39}$/.test(name) && ((nullable && n === null) ||
        (typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= 1e12)));
  }
  if (!valid(parameters, false) || (version === 2 && !valid(observations, true))) return;
  const result: StageValues = { parameters: parameters as StageValues['parameters'] };
  if (version === 2) result.observations = observations as StageValues['observations'];
  const row = value as Record<string, unknown>;
  if (['view', 'subquestionId', 'currentStep', 'progress'].some(k => k in row)) {
    const pos = stepPosition(row);
    if (!pos) return;
    result.view = 'walkthrough';
    result.subquestion_id = pos.subquestionId;
    result.current_step = pos.currentStep;
    if ('progress' in row) {
      const p = row.progress;
      if (typeof p !== 'number' || !(p >= 0 && p <= 1)) return;
      result.progress = p;
    }
    return result;
  }
  if (Object.keys(result.parameters).length || Object.keys(result.observations ?? {}).length) return result;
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

export const MATHSTAGE_CSP_META =
  '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\' \'unsafe-eval\'; style-src \'unsafe-inline\'; img-src data: blob:; font-src data:; frame-src \'self\' about:; connect-src \'none\'; form-action \'none\'; base-uri \'none\'">';

export function injectMathStageCsp(html: string): string {
  const source = html || '';
  if (/<head(?:\s[^>]*)?>/i.test(source)) {
    return source.replace(/<head(?:\s[^>]*)?>/i, match => `${match}\n${MATHSTAGE_CSP_META}`);
  }
  if (/<html(?:\s[^>]*)?>/i.test(source)) {
    return source.replace(/<html(?:\s[^>]*)?>/i, match => `${match}\n<head>${MATHSTAGE_CSP_META}</head>`);
  }
  return `${MATHSTAGE_CSP_META}\n${source}`;
}

function stepPosition(row: Record<string, unknown>): Step | undefined {
  const { view, subquestionId, currentStep } = row;
  if (view === 'walkthrough' && typeof subquestionId === 'string' &&
      /^[\p{L}\p{N}_.:-]{1,64}$/u.test(subquestionId) &&
      typeof currentStep === 'number' && Number.isInteger(currentStep) &&
      currentStep >= 0 && currentStep < 64) return { subquestionId, currentStep };
}

type Control = { op: 'guide' } | { op: 'pause' } | { op: 'intro'; caption: string } | ({ op: 'gotoStep' } & Step);

export function controlStage(frame: Window, request: Control): Promise<Step | number | true | undefined> {
  return new Promise(resolve => {
    const { port1, port2 } = new MessageChannel();
    const finish = (row?: Record<string, unknown>) => {
      clearTimeout(timer);
      port1.close();
      if (row?.status !== 'applied') return resolve(undefined);
      if (request.op === 'guide') {
        const index = row.guideIndex;
        return resolve(typeof index === 'number' && Number.isInteger(index) &&
          index >= 0 && index < 32 ? index : undefined);
      }
      if (request.op === 'intro') return resolve(true);
      const pos = stepPosition(row);
      if (request.op === 'gotoStep' && (pos?.currentStep !== request.currentStep ||
          pos.subquestionId !== request.subquestionId)) return resolve(undefined);
      resolve(pos);
    };
    const timer = setTimeout(finish, 500);
    port1.onmessage = e => finish(e.data);
    port1.onmessageerror = () => finish();
    try {
      frame.postMessage({ type: 'mathstage:control', ...request }, '*', [port2]);
    } catch {
      port2.close();
      finish();
    }
  });
}
