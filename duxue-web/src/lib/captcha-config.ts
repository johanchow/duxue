export type CaptchaConfig =
  | { provider: 'aliyun'; prefix: string; scene: string }
  | { provider: 'turnstile'; siteKey: string };

export function resolveCaptchaConfig(
  env: Record<string, string | undefined>,
  scene: 'web' | 'app',
): CaptchaConfig {
  const explicit = (env.CAPTCHA_PROVIDER || '').trim().toLowerCase();
  const siteKey = (env.TURNSTILE_SITE_KEY || '').trim();
  const prefix = (env.CAPTCHA_PREFIX || '').trim();
  const useTurnstile =
    explicit === 'turnstile' || (!explicit && Boolean(siteKey) && !prefix);
  if (useTurnstile) {
    return { provider: 'turnstile', siteKey };
  }
  const sceneId =
    scene === 'app'
      ? (env.CAPTCHA_APP_SCENE_ID || '').trim()
      : (env.CAPTCHA_WEB_SCENE_ID || '').trim();
  return { provider: 'aliyun', prefix, scene: sceneId };
}
