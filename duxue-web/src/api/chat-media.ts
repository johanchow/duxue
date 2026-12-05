/**
 * L0 Shared Contract for extensible inline chat media (image / audio / video / forward-compatible).
 */

export type ChatMediaKind = 'image' | 'audio' | 'video' | 'unknown';

export interface ChatMediaItem {
  kind: ChatMediaKind;
  rawKind: string;
  url?: string;
  posterUrl?: string;
  title?: string;
  sourceTitle?: string;
  sourceUrl?: string;
  durationMs?: number;
  mimeType?: string;
}

const KNOWN_MEDIA_KINDS = new Set<string>(['image', 'audio', 'video']);

function isSafeMediaUrl(url: unknown): url is string {
  return (
    typeof url === 'string' &&
    (url.startsWith('https://') ||
      url.startsWith('data:image/') ||
      url.startsWith('data:audio/') ||
      url.startsWith('/api/'))
  );
}

function isSafeHttpLink(url: unknown): url is string {
  return (
    typeof url === 'string' &&
    (url.startsWith('https://') || url.startsWith('http://'))
  );
}

export function parseChatMediaItem(raw: unknown): ChatMediaItem | null {
  if (!raw || typeof raw !== 'object') return null;
  const item = raw as Record<string, unknown>;
  const rawKind = typeof item.kind === 'string' ? item.kind.trim() : '';
  if (!rawKind) return null;
  const kind: ChatMediaKind = KNOWN_MEDIA_KINDS.has(rawKind)
    ? (rawKind as ChatMediaKind)
    : 'unknown';
  const url = isSafeMediaUrl(item.url) ? item.url : undefined;
  const posterUrl = isSafeMediaUrl(item.poster_url) ? item.poster_url : undefined;
  const sourceUrl = isSafeHttpLink(item.source_url) ? item.source_url : undefined;
  const title = typeof item.title === 'string' && item.title.trim() ? item.title.trim() : undefined;
  const sourceTitle =
    typeof item.source_title === 'string' && item.source_title.trim()
      ? item.source_title.trim()
      : undefined;
  const durationMs =
    typeof item.duration_ms === 'number' && Number.isFinite(item.duration_ms) && item.duration_ms > 0
      ? item.duration_ms
      : undefined;
  const mimeType =
    typeof item.mime_type === 'string' && item.mime_type.trim() ? item.mime_type.trim() : undefined;

  if (!url && !sourceUrl) return null;
  return {
    kind,
    rawKind,
    url,
    posterUrl,
    title,
    sourceTitle,
    sourceUrl,
    durationMs,
    mimeType,
  };
}

export function parseChatMediaList(raw: unknown): ChatMediaItem[] {
  if (!Array.isArray(raw)) return [];
  const out: ChatMediaItem[] = [];
  for (const entry of raw) {
    const parsed = parseChatMediaItem(entry);
    if (parsed) out.push(parsed);
  }
  return out;
}
