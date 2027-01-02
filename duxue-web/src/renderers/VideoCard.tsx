'use client';

import { useState } from 'react';

const BILI_ALLOWED_PARAMS = new Set([
  'bvid',
  'page',
  'high_quality',
  'danmaku',
  'autoplay',
]);

export function safeHttpsUrl(value?: string): URL | null {
  if (!value) return null;
  try {
    const url = new URL(value.trim());
    if (url.protocol === 'https:' && url.hostname && !url.username && !url.password) {
      return url;
    }
  } catch {
    // Malformed URL
  }
  return null;
}

export function validateVerifiedEmbedUrl(embedUrl?: string): string | null {
  const url = safeHttpsUrl(embedUrl);
  if (!url) return null;
  if (url.hostname.toLowerCase() !== 'player.bilibili.com' || url.pathname !== '/player.html') {
    return null;
  }
  for (const key of url.searchParams.keys()) {
    if (!BILI_ALLOWED_PARAMS.has(key)) return null;
  }
  const bvid = url.searchParams.get('bvid') || '';
  if (!/^BV[A-Za-z0-9]{10}$/.test(bvid)) return null;
  const page = url.searchParams.get('page') || '1';
  if (!/^[1-9][0-9]{0,4}$/.test(page)) return null;
  return url.href;
}

export function VideoCard({
  title,
  sourceUrl,
  sourceDomain,
  watchGuide,
  embedUrl,
  playableInline = false,
}: {
  title?: string;
  sourceUrl?: string;
  sourceDomain?: string;
  watchGuide?: string;
  embedUrl?: string;
  playableInline?: boolean;
}) {
  const [playing, setPlaying] = useState(false);
  const src = safeHttpsUrl(sourceUrl);
  const verifiedEmbed = playableInline ? validateVerifiedEmbedUrl(embedUrl) : null;
  const domain = sourceDomain?.trim() || src?.hostname || '';

  return (
    <div
      className="video-ref-block"
      style={{
        border: '1px solid #e2e8f0',
        borderRadius: 12,
        padding: '12px 14px',
        margin: '8px 0',
        background: '#f8fafc',
      }}
    >
      {title && (
        <p className="video-ref-title" style={{ margin: '0 0 6px', fontWeight: 600 }}>
          {title}
        </p>
      )}
      {watchGuide && (
        <p className="video-ref-guide" style={{ margin: '0 0 8px', fontSize: 13, color: '#475569' }}>
          {watchGuide}
        </p>
      )}
      {playing && verifiedEmbed ? (
        <div style={{ margin: '8px 0' }}>
          <div style={{ position: 'relative', width: '100%', paddingTop: '56.25%', borderRadius: 8, overflow: 'hidden', background: '#0f172a' }}>
            <iframe
              src={verifiedEmbed}
              title={title || '参考教学视频'}
              style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', border: 0 }}
              allow="fullscreen; encrypted-media; picture-in-picture"
              allowFullScreen
              referrerPolicy="strict-origin-when-cross-origin"
              sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"
            />
          </div>
          <div style={{ marginTop: 6, display: 'flex', gap: 10, alignItems: 'center', fontSize: 13 }}>
            <button
              type="button"
              onClick={() => setPlaying(false)}
              style={{ padding: '4px 10px', borderRadius: 6, border: '1px solid #cbd5e1', background: '#fff', cursor: 'pointer' }}
            >
              收起播放器
            </button>
            {src && (
              <a href={src.href} target="_blank" rel="noreferrer">
                新窗口打开 · {domain} ↗
              </a>
            )}
          </div>
        </div>
      ) : (
        <div className="video-ref-source" style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          {verifiedEmbed && (
            <button
              type="button"
              onClick={() => setPlaying(true)}
              style={{
                padding: '6px 12px',
                borderRadius: 8,
                border: 'none',
                background: '#2563eb',
                color: '#fff',
                fontWeight: 500,
                fontSize: 13,
                cursor: 'pointer',
              }}
            >
              ▶ 站内播放
            </button>
          )}
          {src ? (
            <a href={src.href} target="_blank" rel="noreferrer" style={{ fontSize: 13, color: '#2563eb' }}>
              {verifiedEmbed ? `原站打开 · ${domain} ↗` : `前往观看 · ${domain} ↗`}
            </a>
          ) : (
            <span style={{ fontSize: 13, color: '#64748b' }}>参考视频链接暂不可用</span>
          )}
        </div>
      )}
    </div>
  );
}
