import type { NextConfig } from 'next';
const config: NextConfig = {
  devIndicators: false,
  output: process.env.DUXUE_WEB_STANDALONE === '1' ? 'standalone' : undefined,
  turbopack: { root: process.cwd() },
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
              "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; img-src 'self' data: blob:",
          },
        ],
      },
    ];
  },
};
export default config;
