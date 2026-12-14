import { BrandLogo } from '../src/ui/BrandLogo';
import type { GetServerSideProps } from 'next';
import CaptchaButton, { type CaptchaConfig } from '../src/CaptchaButton';
import { useI18n } from '../src/i18n';
import { resolveCaptchaConfig } from '../src/lib/captcha-config';

declare global {
  interface Window {
    DuxueCaptcha?: { postMessage: (token: string) => void };
  }
}

export const getServerSideProps: GetServerSideProps<{ captcha: CaptchaConfig }> = async () => ({
  props: {
    captcha: resolveCaptchaConfig(process.env, 'app'),
  },
});

export default function AppCaptcha({ captcha }: { captcha: CaptchaConfig }) {
  const { pick, t } = useI18n();
  return (
    <main style={{ maxWidth: 460, margin: '0 auto', padding: 24 }}>
      <div className="captcha-brand"><BrandLogo /><strong>{t('brandName')}</strong></div>
      <h1>{pick('人机验证', 'Security Verification')}</h1>
      <p>{pick('完成验证后，知芽会发送验证码。', 'Complete verification to receive your code.')}</p>
      <CaptchaButton config={captcha} className="primary" label={pick('开始验证', 'Verify')}
        onVerified={(token) => window.DuxueCaptcha?.postMessage(token)} />
    </main>
  );
}
