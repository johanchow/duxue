import {
  getActiveLocale,
  getBrowserTimezone,
  STAGE_LABELS,
  translate,
} from './i18n/messages.ts';
import { createSseParser } from './api/sse.ts';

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

export async function turn(
  body: object,
  progress: (stage: string) => void,
  signal?: AbortSignal,
) {
  const response = await fetch('/api/v1/agent/turns', {
    method: 'POST',
    signal,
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
  const state: { hasResult: boolean; result: unknown; error: Error | null } = {
    hasResult: false,
    result: undefined,
    error: null,
  };
  const parser = createSseParser(frame => {
    if (state.hasResult || state.error) return;
    let event: { type?: string; value?: any };
    try {
      event = JSON.parse(frame.data);
    } catch {
      state.error = new Error(
        locale === 'en-US'
          ? 'Received malformed stream data. Please retry.'
          : '响应数据格式异常，请稍后重试',
      );
      return;
    }
    if (event.type === 'result') {
      state.hasResult = true;
      state.result = traceparent
        ? { ...event.value, _traceparent: traceparent }
        : event.value;
      return;
    }
    if (event.type === 'error') {
      state.error = new Error(
        typeof event.value?.detail === 'string'
          ? event.value.detail
          : locale === 'en-US'
            ? 'Task did not complete. Please retry later.'
            : '任务暂未完成，请稍后重试',
      );
      return;
    }
    if (event.type === 'stage') {
      progress(stageLabels[event.value] || (locale === 'en-US' ? 'Generating' : '正在生成'));
    }
  });
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        parser.end();
        if (state.error) throw state.error;
        if (state.hasResult) return state.result;
        throw new Error(
          locale === 'en-US'
            ? 'Connection closed. Please retry to recover this turn.'
            : '连接已断开，请重试以恢复本轮结果',
        );
      }
      parser.feed(value);
      if (state.error) throw state.error;
      if (state.hasResult) return state.result;
    }
  } finally {
    reader.releaseLock();
  }
}
