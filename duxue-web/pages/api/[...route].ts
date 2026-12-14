import type { NextApiRequest, NextApiResponse } from 'next';
import { randomUUID } from 'node:crypto';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { resolve } from 'node:path';
import { allowed } from '../../src/routes';
import { clientAddress } from '../../src/client-address';
import { sessionStore, type TokenPair } from '../../src/web-sessions';

const base = process.env.DUXUE_API_URL || 'http://127.0.0.1:8000';
const cookie = 'duxue_web_session';
export const config = { api: { bodyParser: false, responseLimit: false } };

async function handler(req: NextApiRequest, res: NextApiResponse) {
  const method = req.method || 'GET';
  const path = (req.query.route as string[]).join('/');
  res.setHeader('Cache-Control', 'private, no-store');
  if (
    method !== 'GET' &&
    (!req.headers.origin ||
      (process.env.GUARDIAN_WEB_ORIGIN
        ? req.headers.origin !== process.env.GUARDIAN_WEB_ORIGIN
        : new URL(req.headers.origin).host !== req.headers.host))
  )
    return res.status(403).end();
  if (method !== 'GET') {
    const chunks: Buffer[] = [];
    let size = 0;
    const limit = path === 'materials' ? 10 * 1024 * 1024 : 128 * 1024;
    for await (const chunk of req) {
      size += chunk.length;
      if (size > limit) return res.status(413).end();
      chunks.push(chunk);
    }
    const raw = Buffer.concat(chunks);
    try {
      req.body =
        path === 'materials'
          ? raw
          : raw.length
            ? JSON.parse(raw.toString())
            : undefined;
    } catch {
      return res.status(400).end();
    }
  }
  const loopback = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i.test(req.headers.host || '') &&
    ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress || '');
  const directory = process.env.DUXUE_WEB_SESSION_DIR ||
    (loopback ? resolve('.local', 'guardian-web-sessions') : undefined);
  const sessions = sessionStore(directory);
  const sid = req.cookies[cookie] || '';
  const session = sessions.get(sid);
  const setCookie = (value: string, age: number) =>
    res.setHeader(
      'Set-Cookie',
      cookie +
        '=' +
        value +
        '; HttpOnly; SameSite=Lax; Path=/; Max-Age=' +
        age +
        (process.env.NODE_ENV === 'production' ? '; Secure' : ''),
    );
  if (method === 'POST' && path === 'logout') {
    sessions.delete(sid);
    setCookie('', 0);
    if (session) {
      await session.refreshing?.catch(() => {});
      await fetch(base + '/auth/logout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: session.pair.refresh_token }),
      });
    }
    return res.status(204).end();
  }
  const json = (body: unknown) => ({
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const forwardedLocaleHeaders = (): Record<string, string> => ({
    ...(typeof req.headers['accept-language'] === 'string'
      ? { 'Accept-Language': req.headers['accept-language'] }
      : {}),
    ...(typeof req.headers['x-timezone'] === 'string'
      ? { 'X-Timezone': req.headers['x-timezone'] }
      : {}),
    ...(typeof req.headers['x-response-locale'] === 'string'
      ? { 'X-Response-Locale': req.headers['x-response-locale'] }
      : {}),
    ...(typeof req.headers['x-content-locale'] === 'string'
      ? { 'X-Content-Locale': req.headers['x-content-locale'] }
      : {}),
  });
  if (
    method === 'POST' &&
    ['auth/login', 'auth/register', 'auth/email-code/send', 'auth/sms-code/send'].includes(path)
  ) {
    const address = clientAddress(
      req.socket.remoteAddress,
      req.headers['x-real-ip'],
      process.env.GUARDIAN_TRUSTED_EDGE_IP,
    );
    const options = json(req.body);
    const r = await fetch(base + '/' + path, {
      ...options,
      headers: {
        ...options.headers,
        ...forwardedLocaleHeaders(),
        ...(address ? { 'X-Forwarded-For': address } : {}),
      },
    });
    if (!r.ok || path.endsWith('/send'))
      return res.status(r.status).send(await r.text());
    const pair = (await r.json()) as TokenPair;
    sessions.pruneExpired();
    sessions.delete(sid);
    const key = randomUUID();
    sessions.set(key, { pair, expires: Date.now() + 86400000 });
    setCookie(key, 86400);
    return res.status(200).json({ authenticated: true });
  }
  if (!session) return res.status(401).end();
  if (method === 'GET' && path === 'session')
    return res.json({ authenticated: true });
  const upload = path === 'materials' && method === 'POST';
  if (!upload && !allowed(method, path)) return res.status(404).end();
  const query = new URL(req.url!, 'http://localhost').search;
  const endpoint = upload ? 'guardian/experience/attachments/upload-url' : path;
  const extension = (
    { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp' } as Record<
      string,
      string
    >
  )[req.headers['content-type'] || ''];
  if (upload && !extension) return res.status(415).end();
  const body = upload
    ? { extension, content_type: req.headers['content-type'] }
    : req.body;
  const call = (accessToken: string) =>
    fetch(base + '/' + endpoint + query, {
      method,
      redirect: 'error',
      headers: {
        Authorization: 'Bearer ' + accessToken,
        'Content-Type': 'application/json',
        Accept: req.headers.accept || 'application/json',
        ...forwardedLocaleHeaders(),
        ...(path.includes('/audio/') && typeof req.headers.range === 'string'
          ? { Range: req.headers.range }
          : {}),
        ...(typeof req.headers.traceparent === 'string'
          ? { traceparent: req.headers.traceparent }
          : {}),
        ...(typeof req.headers['x-duxue-thread-id'] === 'string'
          ? { 'X-Duxue-Thread-Id': req.headers['x-duxue-thread-id'] }
          : {}),
      },
      body: method === 'GET' ? undefined : JSON.stringify(body),
    });
  const initialAccess = session.pair.access_token;
  let response = await call(initialAccess);
  if (response.status === 401) {
    if (session.pair.access_token === initialAccess) session.refreshing ??= (async () => {
      const r = await fetch(
        base + '/auth/refresh',
        json({ refresh_token: session.pair.refresh_token }),
      );
      if (!r.ok) {
        if (r.status === 401) sessions.delete(sid);
        throw new Error('refresh');
      }
      const pair = (await r.json()) as TokenPair;
      session.pair = pair;
      if (sessions.get(sid) !== session) throw new Error('session ended');
      sessions.set(sid, session);
    })().finally(() => {
      session.refreshing = undefined;
    });
    try {
      await session.refreshing;
    } catch {
      return res.status(sessions.get(sid) ? 503 : 401).end();
    }
    response = await call(session.pair.access_token);
  }
  if (upload && response.ok) {
    const target = await response.json();
    const put = await fetch(target.upload_url, {
      method: 'PUT',
      headers: target.headers,
      body: req.body,
      redirect: 'error',
    });
    return put.ok ? res.json({ key: target.oss_key }) : res.status(502).end();
  }
  res.status(response.status);
  res.setHeader(
    'Content-Type',
    response.headers.get('content-type') || 'application/json',
  );
  if (path.includes('/audio/')) {
    for (const header of ['accept-ranges', 'content-range', 'content-length']) {
      const value = response.headers.get(header);
      if (value) res.setHeader(header, value);
    }
  }
  const disposition = response.headers.get('content-disposition');
  if (disposition) res.setHeader('Content-Disposition', disposition);
  const traceparent = response.headers.get('x-duxue-traceparent');
  if (traceparent) res.setHeader('X-Duxue-Traceparent', traceparent);
  if (response.headers.get('content-type')?.startsWith('text/event-stream'))
    res.setHeader('X-Accel-Buffering', 'no');
  if (response.body)
    await pipeline(Readable.fromWeb(response.body as never), res);
  else res.end();
}
export default async function route(req: NextApiRequest, res: NextApiResponse) {
  try {
    await handler(req, res);
  } catch {
    if (!res.headersSent)
      res.status(502).json({ detail: '服务连接失败，请稍后重试' });
    else res.end();
  }
}
