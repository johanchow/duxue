export async function api(
  path: string,
  method = 'GET',
  body?: unknown,
  extraHeaders?: Record<string, string>,
) {
  const file = body instanceof File;
  const r = await fetch('/api/' + path, {
    method,
    cache: 'no-store',
    headers: {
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
    throw new Error(
      message === 'account not found'
        ? '该联系方式尚未注册，可使用当前验证码注册。'
        : message === 'email already registered' || message === 'phone already registered'
          ? '该联系方式已有账号，请登录。'
          : message ||
            (
              {
                429: '操作频繁，请稍后重试',
                409: '内容版本已更新，请重新打开',
                503: '服务暂不可用，请稍后重试',
              } as Record<number, string>
            )[r.status] ||
            '操作失败，请重试',
    );
  }
  return r.status === 204 ? null : r.json();
}

export async function turn(body: object, progress: (stage: string) => void) {
  const response = await fetch('/api/v1/agent/turns', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(body),
  });
  if (response.status === 401) window.dispatchEvent(new Event('session-ended'));
  if (!response.ok || !response.body)
    throw new Error('任务未能开始，请重新登录或稍后重试');
  const traceparent = response.headers.get('x-duxue-traceparent') || '';
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) throw new Error('连接已断开，请重试以恢复本轮结果');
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
              {
                read: '读取材料',
                solve: '核验解题过程',
                explain: '组织讲解',
                route: '理解任务',
                draft: '拟定教学内容',
                check: '检查教学内容',
                revise: '修订草稿',
                recheck: '复核修订结果',
                verify_grading: '逐题核验作答',
                author_lesson: '编排讲义与练习',
                verify_variants: '独立自验变式题',
                author_creative: '制作教学素材',
              } as Record<string, string>
            )[event.value] || '正在生成',
          );
      }
    }
  } finally {
    reader.releaseLock();
  }
}
