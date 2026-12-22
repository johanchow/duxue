import { config } from './config';

function isLoopbackUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw);
    return (
      (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
      ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(parsed.hostname)
    );
  } catch {
    return false;
  }
}

/**
 * Best-effort hot-reload notification for local development API servers.
 * Only active in ADMIN_ENV=test and restricted to loopback URLs so saving a
 * working draft immediately refreshes the local business API without waiting
 * for the background poll interval.
 */
export async function notifyDevApiReload(): Promise<void> {
  let settings: ReturnType<typeof config>;
  try {
    settings = config();
  } catch {
    return;
  }
  if (settings.environment !== 'test') return;
  const rawList =
    process.env.DEV_API_RELOAD_URLS ?? 'http://127.0.0.1:8000';
  const urls = rawList
    .split(',')
    .map((item) => item.trim().replace(/\/+$/, ''))
    .filter((item) => item.length > 0 && isLoopbackUrl(item));
  await Promise.all(
    urls.map((base) =>
      fetch(`${base}/internal/agent-admin/reload`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${settings.token}` },
        signal: AbortSignal.timeout(1500),
      }).catch(() => {
        // Local API may not be running; background polling will pick it up later.
      }),
    ),
  );
}
