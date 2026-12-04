export const blockKinds = [
  'teaching_notes',
  'markdown',
  'grading_item',
  'variant_question',
  'diagram',
  'photo',
  'illustration',
  'image_asset',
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
    | { kind: 'unknown' }
  );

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
    default:
      return { ...common, kind: 'unknown' };
  }
}
