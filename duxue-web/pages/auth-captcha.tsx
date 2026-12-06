import { BrandLogo } from '../src/ui/BrandLogo';
import type { GetServerSideProps } from 'next';
import CaptchaButton, { type CaptchaConfig } from '../src/CaptchaButton';

declare global {
  interface Window {
    DuxueCaptcha?: { postMessage: (token: string) => void };
  }
}

export const getServerSideProps: GetServerSideProps<{ captcha: CaptchaConfig }> = async () => ({
  props: {
    captcha: {
      prefix: process.env.CAPTCHA_PREFIX || '',
      scene: process.env.CAPTCHA_APP_SCENE_ID || '',
    },
  },
});

export default function AppCaptcha({ captcha }: { captcha: CaptchaConfig }) {
  return (
    <main style={{ maxWidth: 460, margin: '0 auto', padding: 24 }}>
      <div className="captcha-brand"><BrandLogo /><strong>知芽</strong></div>
      <h1>人机验证</h1>
      <p>完成验证后，知芽会发送验证码。</p>
      <CaptchaButton config={captcha} className="primary" label="开始验证"
        onVerified={(token) => window.DuxueCaptcha?.postMessage(token)} />
    </main>
  );
}
