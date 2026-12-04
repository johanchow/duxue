// The adult workbench currently preserves the accessible caption for chat visuals.
// Artifact diagrams and photographs use their own document block renderers.
export const unsupportedAllowlist = {
  chatVisual: [
    'steps',
    'compare',
    'segment',
    'number_line',
    'svg',
    'web_photo',
  ],
} as const;

export function chatVisualCaption(raw: unknown): string | undefined {
  if (typeof raw !== 'object' || !raw) return;
  const { kind, alt } = raw as Record<string, unknown>;
  if (!unsupportedAllowlist.chatVisual.some((item) => item === kind)) return;
  if (typeof alt === 'string' && alt.trim().length > 0 && alt.length <= 250)
    return alt;
}
