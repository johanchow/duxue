import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveCaptchaConfig } from '../src/lib/captcha-config.ts';

test('resolveCaptchaConfig defaults to aliyun when CN prefix/scene configured', () => {
  const webCfg = resolveCaptchaConfig(
    { CAPTCHA_PREFIX: 'kcl52t', CAPTCHA_WEB_SCENE_ID: 'web-scene', CAPTCHA_APP_SCENE_ID: 'app-scene' },
    'web',
  );
  assert.deepEqual(webCfg, { provider: 'aliyun', prefix: 'kcl52t', scene: 'web-scene' });

  const appCfg = resolveCaptchaConfig(
    { CAPTCHA_PREFIX: 'kcl52t', CAPTCHA_WEB_SCENE_ID: 'web-scene', CAPTCHA_APP_SCENE_ID: 'app-scene' },
    'app',
  );
  assert.deepEqual(appCfg, { provider: 'aliyun', prefix: 'kcl52t', scene: 'app-scene' });
});

test('resolveCaptchaConfig selects turnstile explicitly or when only TURNSTILE_SITE_KEY is set', () => {
  const explicit = resolveCaptchaConfig(
    { CAPTCHA_PROVIDER: 'turnstile', TURNSTILE_SITE_KEY: '0x4AAAAAA_test', CAPTCHA_PREFIX: 'kcl52t' },
    'web',
  );
  assert.deepEqual(explicit, { provider: 'turnstile', siteKey: '0x4AAAAAA_test' });

  const implicit = resolveCaptchaConfig(
    { TURNSTILE_SITE_KEY: '0x4AAAAAA_us' },
    'app',
  );
  assert.deepEqual(implicit, { provider: 'turnstile', siteKey: '0x4AAAAAA_us' });
});
