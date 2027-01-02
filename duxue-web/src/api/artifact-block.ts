export const containerKinds = ['block_doc', 'interactive_stage'] as const;
export const docLayoutModes = ['scroll', 'paged', 'print'] as const;

export const blockKinds = [
  'teaching_notes',
  'markdown',
  'grading_item',
  'variant_question',
  'diagram',
  'photo',
  'video_ref',
  'illustration',
  'image_asset',
  'audio_asset',
  'stage_ref',
] as const;
export type BlockKind = (typeof blockKinds)[number];

type Common = { block_id?: string; heading?: string };
export type ArtifactBlock = Common &
  (
    | { kind: 'teaching_notes' | 'markdown'; text?: string }
    | {
        kind: 'grading_item' | 'variant_question';
        stem?: string;
        label?: string;
        page?: number;
        mark_anchor?: number[];
        badge_no?: number;
        student_answer?: string;
        status?: string;
        explanation?: string;
        reference_answers?: Record<string, string>;
        score_earned?: number;
        score_possible?: number;
      }
    | {
        kind: 'diagram';
        source?: string;
        title?: string;
        caption?: string;
        format?: string;
      }
    | {
        kind: 'photo' | 'illustration' | 'image_asset';
        data_url?: string;
        source_url?: string;
        source_title?: string;
        caption?: string;
        note?: string;
      }
    | {
        kind: 'video_ref';
        title?: string;
        source_url?: string;
        source_domain?: string;
        thumbnail_url?: string;
        embed_url?: string;
        playable_inline?: boolean;
        watch_guide?: string;
        caption?: string;
      }
    | {
        kind: 'audio_asset';
        data_url?: string;
        title?: string;
        caption?: string;
        mime_type?: 'audio/mpeg';
      }
    | {
        kind: 'stage_ref';
        artifact_id?: string;
        version?: number;
        title?: string;
        available?: boolean;
      }
    | { kind: 'unknown' }
  );

export function audioSource(value?: string): string | undefined {
  if (!value || /[\s\\]/.test(value)) return;
  if (/^data:audio\/mpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(value)) return value;
  try {
    const base = 'https://duxue.invalid';
    const url = new URL(value, base);
    if (value.startsWith('/api/')) {
      if (/^\/api\/v1\/artifacts\/[\w-]+\/audio\/[\w-]+\?version=[1-9]\d*$/.test(value)) return value;
    } else if (value.startsWith('https://') && !url.username && !url.password) {
      return url.href;
    }
  } catch {
    // Malformed media address.
  }
}

export function parseBlock(value: unknown): ArtifactBlock {
  if (!value || typeof value !== 'object') return { kind: 'unknown' };
  const row = value as Record<string, unknown>;
  const text = (key: string) =>
    typeof row[key] === 'string' ? (row[key] as string) : undefined;
  const number = (key: string) =>
    typeof row[key] === 'number' && Number.isFinite(row[key])
      ? (row[key] as number)
      : undefined;
  const common = { block_id: text('block_id'), heading: text('heading') };
  const kind = row.kind;
  switch (kind) {
    case 'teaching_notes':
    case 'markdown':
      return { ...common, kind, text: text('text') };
    case 'variant_question':
    case 'grading_item': {
      const answers = row.reference_answers;
      return {
        ...common,
        kind,
        stem: text('stem'),
        label: text('label'),
        page: number('page'),
        ...(Array.isArray(row.mark_anchor) && row.mark_anchor.length === 2 &&
          row.mark_anchor.every(v => typeof v === 'number' && v >= 0 && v <= 1)
          ? { mark_anchor: row.mark_anchor } : {}),
        ...(Number.isSafeInteger(row.badge_no) && Number(row.badge_no) > 0 ? { badge_no: Number(row.badge_no) } : {}),
        status: text('status'),
        student_answer: text('student_answer'),
        explanation: text('explanation'),
        score_earned: number('score_earned'),
        score_possible: number('score_possible'),
        reference_answers:
          answers && typeof answers === 'object'
            ? Object.fromEntries(
                Object.entries(answers).filter(
                  ([, v]) => typeof v === 'string',
                ),
              )
            : undefined,
      };
    }
    case 'diagram':
      return {
        ...common,
        kind,
        source: text('source'),
        format: text('format'),
        title: text('title'),
        caption: text('caption'),
      };
    case 'audio_asset':
      return {
        ...common,
        kind,
        data_url: audioSource(text('data_url')),
        title: text('title'),
        caption: text('caption'),
        mime_type: row.mime_type === 'audio/mpeg' ? 'audio/mpeg' : undefined,
      };
    case 'video_ref':
      return {
        ...common,
        kind,
        title: text('title'),
        source_url: text('source_url'),
        source_domain: text('source_domain'),
        thumbnail_url: text('thumbnail_url'),
        embed_url: text('embed_url'),
        playable_inline: row.playable_inline === true,
        watch_guide: text('watch_guide'),
        caption: text('caption'),
      };
    case 'photo':
    case 'illustration':
    case 'image_asset':
      return {
        ...common,
        kind,
        data_url: text('data_url'),
        source_url: text('source_url'),
        source_title: text('source_title'),
        caption: text('caption'),
        note: text('note'),
      };
    case 'stage_ref': {
      const summary =
        row.stage_summary && typeof row.stage_summary === 'object'
          ? (row.stage_summary as Record<string, unknown>)
          : undefined;
      const target = summary ?? row;
      const id = typeof target.artifact_id === 'string' ? target.artifact_id : undefined;
      const version = typeof target.version === 'number' ? target.version : undefined;
      return {
        ...common,
        kind,
        artifact_id: id,
        version,
        title:
          (typeof summary?.title === 'string' && summary.title) ||
          text('title'),
        available: Boolean(id && /^[\w-]+$/.test(id) && version && version > 0 &&
          Number.isSafeInteger(version) && (row.stage_summary === undefined
            ? row.available !== false
            : summary?.available === true)),
      };
    }
    default:
      return { ...common, kind: 'unknown' };
  }
}
