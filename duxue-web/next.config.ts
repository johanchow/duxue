import type { NextConfig } from 'next';
const config: NextConfig = {
  transpilePackages: ['aliyun-auikit-aicall', 'aliyun-rtc-sdk'],
  devIndicators: false,
  output: process.env.DUXUE_WEB_STANDALONE === '1' ? 'standalone' : undefined,
  turbopack: {
    root: process.cwd(),
    resolveAlias: {
      'aliyun-rtc-sdk': 'aliyun-rtc-sdk/dist/aliyun-rtc-sdk.es.js',
    },
  },
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'same-origin' },
          {
            key: 'Content-Security-Policy',
            value:
              "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; frame-src 'self' https://challenges.cloudflare.com https://player.bilibili.com; img-src 'self' data: blob: https://o.alicdn.com https://g.alicdn.com https://x.alicdn.com https://static-captcha.aliyuncs.com https://challenges.cloudflare.com",
          },
        ],
      },
      // Aliyun's CAPTCHA CDN requires the requesting site's origin.
      ...['/', '/chat/:threadId', '/auth-captcha'].map((source) => ({
        source,
        headers: [
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        ],
      })),
    ];
  },
};
export default config;
