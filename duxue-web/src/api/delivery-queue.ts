import type { Target } from './delivery';

export type DeliveryQueueState = {
  items: Target[];
  index: number;
};

export const MAX_DELIVERY_QUEUE_ITEMS = 12;

const UUID_RE =
  /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const POS_INT_RE = /^[1-9][0-9]*$/;

export function validTarget(item: Target) {
  return (
    UUID_RE.test(item.id) &&
    Number.isSafeInteger(item.version) &&
    item.version >= 1 &&
    item.version <= 2147483647
  );
}

export function parseDeliveryQueue(
  search: string,
): DeliveryQueueState | undefined {
  const params = new URLSearchParams(
    search.startsWith('?') ? search.slice(1) : search,
  );
  const raw = params.get('delivery')?.trim();
  if (!raw) return undefined;

  const items: Target[] = [];
  const seen = new Set<string>();
  for (const part of raw.split(',')) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    const colon = trimmed.lastIndexOf(':');
    if (colon <= 0) continue;
    const id = trimmed.slice(0, colon).trim();
    const verStr = trimmed.slice(colon + 1).trim();
    if (!UUID_RE.test(id) || !POS_INT_RE.test(verStr)) continue;
    const version = Number(verStr);
    if (!validTarget({ id, version })) continue;
    const key = `${id.toLowerCase()}:${version}`;
    if (seen.has(key)) continue;
    seen.add(key);
    items.push({ id: id.toLowerCase(), version });
    if (items.length >= MAX_DELIVERY_QUEUE_ITEMS) break;
  }

  if (!items.length) return undefined;

  const rawIndex = params.get('index');
  const parsedIndex =
    rawIndex !== null && /^[0-9]+$/.test(rawIndex.trim())
      ? Number(rawIndex.trim())
      : 0;
  const index = Math.min(Math.max(0, parsedIndex), items.length - 1);
  return { items, index };
}

export function buildDeliveryQueueUrl(
  pathname: string,
  existingSearch: string,
  queue?: DeliveryQueueState,
): string {
  const params = new URLSearchParams(
    existingSearch.startsWith('?') ? existingSearch.slice(1) : existingSearch,
  );
  for (const field of ['approved', 'stage', 'reveal']) params.delete(field);
  if (queue && queue.items.length > 0) {
    const valid = queue.items
      .filter(validTarget)
      .slice(0, MAX_DELIVERY_QUEUE_ITEMS);
    if (valid.length > 0) {
      params.set(
        'delivery',
        valid.map((item) => `${item.id}:${item.version}`).join(','),
      );
      const clamped = Math.min(Math.max(0, queue.index), valid.length - 1);
      if (valid.length > 1) params.set('index', String(clamped));
      else params.delete('index');
    } else {
      params.delete('delivery');
      params.delete('index');
    }
  } else {
    params.delete('delivery');
    params.delete('index');
  }
  const qs = params.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}
