export const MAX_TRANSIENT_POLL_RETRIES = 5;

const BACKOFF_DELAYS_MS = [1500, 2500, 4000, 6000, 8000] as const;

export function isTransientPollError(error: unknown): boolean {
  const status =
    typeof error === 'object' && error !== null && 'status' in error
      ? (error as { status?: unknown }).status
      : undefined;
  if (typeof status !== 'number') return true; // Network disconnect / fetch failure
  return status === 429 || status >= 500;
}

export function shouldRetryCoursewarePoll({
  isCourseware,
  wasInFlight,
  hasLoaded,
  consecutiveFailures,
  error,
}: {
  isCourseware: boolean;
  wasInFlight: boolean;
  hasLoaded: boolean;
  consecutiveFailures: number;
  error: unknown;
}): boolean {
  if (!isCourseware) return false;
  if (!wasInFlight && hasLoaded) return false;
  if (consecutiveFailures >= MAX_TRANSIENT_POLL_RETRIES) return false;
  return isTransientPollError(error);
}

export function nextTransientRetryDelayMs(failureNumber: number): number {
  const idx = Math.max(0, Math.min(failureNumber - 1, BACKOFF_DELAYS_MS.length - 1));
  return BACKOFF_DELAYS_MS[idx];
}
