import {
  getActiveLocale,
  getBrowserTimezone,
  STAGE_LABELS,
  translate,
} from './i18n/messages.ts';

export const stageLabels: Record<string, string> = STAGE_LABELS['zh-CN'];

function localeHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    'Accept-Language': getActiveLocale(),
  };
  const tz = getBrowserTimezone();
  if (tz) headers['X-Timezone'] = tz;
  return headers;
}

export async function api(
  path: string,
  method = 'GET',
  body?: unknown,
  extraHeaders?: Record<string, string>,
  keepalive = false,
) {
  const file = body instanceof File;
  const locale = getActiveLocale();
  const r = await fetch('/api/' + path, {
    method,
    keepalive,
    cache: 'no-store',
    headers: {
      ...localeHeaders(),
      ...(body ? { 'Content-Type': file ? body.type : 'application/json' } : {}),
      ...(extraHeaders || {}),
    },
    body: body ? (file ? body : JSON.stringify(body)) : undefined,
  });
  if (!r.ok) {
    if (r.status === 401 && path !== 'session')
      window.dispatchEvent(new Event('session-ended'));
    const detail = (await r.json().catch(() => ({}))).detail;
    const message = typeof detail === 'string' ? detail : detail?.message;
    const error = new Error(
      message === 'account not found'
        ? translate(locale, 'errorAccountNotFound')
        : message === 'email already registered' || message === 'phone already registered'
          ? translate(locale, 'errorAccountExists')
          : message ||
            (
              {
                429: translate(locale, 'errorRateLimited'),
                409: translate(locale, 'errorConflict'),
                503: translate(locale, 'errorUnavailable'),
              } as Record<number, string>
            )[r.status] ||
            translate(locale, 'errorGeneric'),
    ) as Error & { status?: number };
    error.status = r.status;
    throw error;
  }
  return r.status === 204 ? null : r.json();
}

export async function turn(body: object, progress: (stage: string) => void) {
  const response = await fetch('/api/v1/agent/turns', {
    method: 'POST',
    headers: {
      ...localeHeaders(),
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(body),
  });
  const locale = getActiveLocale();
  if (response.status === 401) window.dispatchEvent(new Event('session-ended'));
  if (!response.ok && 'material_refs' in body && [404, 409, 422].includes(response.status)) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === 'string' ? detail : '材料不可用，请重新选择');
  }
  if (!response.ok || !response.body)
    throw new Error(
      locale === 'en-US'
        ? 'Could not start task. Please sign in again or retry later.'
        : '任务未能开始，请重新登录或稍后重试',
    );
  const traceparent = response.headers.get('x-duxue-traceparent') || '';
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done)
        throw new Error(
          locale === 'en-US'
            ? 'Connection closed. Please retry to recover this turn.'
            : '连接已断开，请重试以恢复本轮结果',
        );
      buffer += value;
      let boundary;
      while ((boundary = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (!frame.startsWith('data: ')) continue;
        const event = JSON.parse(frame.slice(6));
        if (event.type === 'result')
          return traceparent
            ? { ...event.value, _traceparent: traceparent }
            : event.value;
        if (event.type === 'error')
          throw new Error(
            typeof event.value.detail === 'string'
              ? event.value.detail
              : '任务暂未完成，请稍后重试',
          );
        if (event.type === 'stage')
          progress(
            (
              stageLabels
            )[event.value] || '正在生成',
          );
      }
    }
  } finally {
    reader.releaseLock();
  }
}
