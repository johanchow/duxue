import { useEffect, useRef, useState, type MouseEventHandler } from 'react';
import { useI18n } from './i18n';
import type { CaptchaConfig } from './lib/captcha-config';

export type { CaptchaConfig } from './lib/captcha-config';

type AliyunOptions = {
  SceneId: string;
  mode: 'popup';
  button: string;
  element: string;
  success: (token: string) => void;
  getInstance: () => void;
  onError: () => void;
};

type TurnstileApi = {
  render: (
    container: HTMLElement,
    options: {
      sitekey: string;
      execution?: 'render' | 'execute';
      appearance?: 'always' | 'execute' | 'interaction-only';
      callback: (token: string) => void;
      'error-callback'?: () => void;
      'expired-callback'?: () => void;
    },
  ) => string;
  execute: (widgetId: string) => void;
  reset: (widgetId: string) => void;
  remove: (widgetId: string) => void;
};

declare global {
  interface Window {
    AliyunCaptchaConfig?: { region: 'cn'; prefix: string };
    initAliyunCaptcha?: (options: AliyunOptions) => void;
    turnstile?: TurnstileApi;
  }
}

let loadingAliyun: Promise<void> | undefined;
let loadingTurnstile: Promise<void> | undefined;

function loadAliyunCaptcha(prefix: string) {
  if (window.initAliyunCaptcha) return Promise.resolve();
  if (!loadingAliyun) {
    window.AliyunCaptchaConfig = { region: 'cn', prefix };
    loadingAliyun = new Promise<void>((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js';
      script.async = true;
      const fail = () => {
        clearTimeout(timeout);
        script.remove();
        reject(new Error('无法加载人机验证'));
      };
      const timeout = setTimeout(fail, 10000);
      script.onload = () => {
        if (!window.initAliyunCaptcha) return fail();
        clearTimeout(timeout);
        resolve();
      };
      script.onerror = fail;
      document.head.append(script);
    }).catch((error) => {
      loadingAliyun = undefined;
      throw error;
    });
  }
  return loadingAliyun;
}

function loadTurnstile() {
  if (window.turnstile) return Promise.resolve();
  if (!loadingTurnstile) {
    loadingTurnstile = new Promise<void>((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      script.async = true;
      script.defer = true;
      const fail = () => {
        clearTimeout(timeout);
        script.remove();
        reject(new Error('Unable to load security verification'));
      };
      const timeout = setTimeout(fail, 10000);
      script.onload = () => {
        if (!window.turnstile) return fail();
        clearTimeout(timeout);
        resolve();
      };
      script.onerror = fail;
      document.head.append(script);
    }).catch((error) => {
      loadingTurnstile = undefined;
      throw error;
    });
  }
  return loadingTurnstile;
}

export default function CaptchaButton({
  config, label, className, disabled, onClickCapture, onVerified,
}: {
  config: CaptchaConfig;
  label: string;
  className?: string;
  disabled?: boolean;
  onClickCapture?: MouseEventHandler<HTMLButtonElement>;
  onVerified: (token: string) => void;
}) {
  const { t } = useI18n();
  const verified = useRef(onVerified);
  verified.current = onVerified;
  const turnstileContainer = useRef<HTMLSpanElement | null>(null);
  const turnstileWidgetId = useRef<string | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  const provider = config.provider || 'aliyun';
  const aliyunPrefix = config.provider === 'aliyun' ? config.prefix : '';
  const aliyunScene = config.provider === 'aliyun' ? config.scene : '';
  const turnstileSiteKey = config.provider === 'turnstile' ? config.siteKey : '';

  useEffect(() => {
    let active = true;
    const unavailable = () => {
      if (!active) return;
      active = false;
      clearTimeout(timer);
      setReady(false);
      setFailed(true);
    };
    const timer = setTimeout(unavailable, 12000);

    if (provider === 'turnstile') {
      if (!turnstileSiteKey) {
        unavailable();
      } else {
        loadTurnstile().then(() => {
          if (!active || !turnstileContainer.current || !window.turnstile) return;
          const widgetId = window.turnstile.render(turnstileContainer.current, {
            sitekey: turnstileSiteKey,
            execution: 'execute',
            appearance: 'interaction-only',
            callback: (token) => {
              if (!active || !token) return;
              verified.current(token);
              if (turnstileWidgetId.current && window.turnstile) {
                window.turnstile.reset(turnstileWidgetId.current);
              }
            },
            'error-callback': unavailable,
            'expired-callback': () => {
              if (turnstileWidgetId.current && window.turnstile) {
                window.turnstile.reset(turnstileWidgetId.current);
              }
            },
          });
          turnstileWidgetId.current = widgetId;
          clearTimeout(timer);
          setReady(true);
          setFailed(false);
        }).catch(unavailable);
      }
      return () => {
        active = false;
        clearTimeout(timer);
        if (turnstileWidgetId.current && window.turnstile) {
          try { window.turnstile.remove(turnstileWidgetId.current); } catch { /* ignore */ }
          turnstileWidgetId.current = null;
        }
      };
    }

    if (!aliyunPrefix || !aliyunScene) unavailable();
    else {
      loadAliyunCaptcha(aliyunPrefix).then(() => {
        if (!active) return;
        window.initAliyunCaptcha!({
          SceneId: aliyunScene,
          mode: 'popup',
          button: '#captcha-trigger',
          element: '#captcha-element',
          success: (token) => { if (active && token) verified.current(token); },
          getInstance: () => {
            if (!active) return;
            clearTimeout(timer);
            setReady(true);
            setFailed(false);
          },
          onError: unavailable,
        });
      }).catch(unavailable);
    }
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [provider, aliyunPrefix, aliyunScene, turnstileSiteKey, retry]);

  const handleClick: MouseEventHandler<HTMLButtonElement> | undefined = failed
    ? () => {
        setFailed(false);
        setRetry((value) => value + 1);
      }
    : provider === 'turnstile'
      ? () => {
          if (turnstileWidgetId.current && window.turnstile) {
            window.turnstile.execute(turnstileWidgetId.current);
          }
        }
      : undefined;

  return (
    <>
      <button key={`${provider}-${retry}-${failed}`} id="captcha-trigger" type="button" className={className}
        disabled={disabled || (!ready && !failed)} aria-busy={!ready && !failed}
        onClickCapture={failed ? undefined : onClickCapture}
        onClick={handleClick}>
        {failed ? t('captchaRetry') : ready ? label : t('captchaLoading')}
      </button>
      <span key={'captcha-' + retry} id="captcha-element" ref={turnstileContainer} />
    </>
  );
}
