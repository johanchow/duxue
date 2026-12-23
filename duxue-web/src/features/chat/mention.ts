export type MentionTrigger = {
  start: number;
  end: number;
  query: string;
};

/**
 * Detects an active `@query` mention immediately before the caret.
 * Requires `@` to be at the start of text or preceded by whitespace so emails do not trigger.
 */
export function findMentionQuery(text: string, caret: number): MentionTrigger | null {
  if (caret <= 0 || caret > text.length) return null;
  const before = text.slice(0, caret);
  const at = before.lastIndexOf('@');
  if (at === -1) return null;
  if (at > 0 && !/\s/.test(before[at - 1])) return null;
  const query = before.slice(at + 1);
  if (/\s/.test(query)) return null;
  return { start: at, end: caret, query };
}

/**
 * Removes the `@query` trigger span from text after a user picks an item from the mention menu.
 */
export function stripMentionTrigger(
  text: string,
  trigger: Pick<MentionTrigger, 'start' | 'end'>,
): { text: string; caret: number } {
  const head = text.slice(0, trigger.start);
  const tail = text.slice(trigger.end);
  const needsSpace = head.length > 0 && tail.length > 0 && !/\s$/.test(head) && !/^\s/.test(tail);
  const combined = head + (needsSpace ? ' ' : '') + tail;
  return { text: combined, caret: head.length + (needsSpace ? 1 : 0) };
}
