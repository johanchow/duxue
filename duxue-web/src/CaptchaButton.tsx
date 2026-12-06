import { useEffect, useRef, useState, type MouseEventHandler } from 'react';

export type CaptchaConfig = { prefix: string; scene: string };

type Options = {
  SceneId: string;
  mode: 'popup';
  button: string;
  element: string;
  success: (token: string) => void;
  getInstance: () => void;
  onError: () => void;
};

declare global {
  interface Window {
    AliyunCaptchaConfig?: { region: 'cn'; prefix: string };
    initAliyunCaptcha?: (options: Options) => void;
  }
}

let loading: Promise<void> | undefined;

function loadCaptcha(prefix: string) {
  if (window.initAliyunCaptcha) return Promise.resolve();
  if (!loading) {
    window.AliyunCaptchaConfig = { region: 'cn', prefix };
    loading = new Promise<void>((resolve, reject) => {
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
      loading = undefined;
      throw error;
    });
  }
  return loading;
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
  const verified = useRef(onVerified);
  verified.current = onVerified;
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const { prefix, scene } = config;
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
    if (!prefix || !scene) unavailable();
    else {
      loadCaptcha(prefix).then(() => {
        if (!active) return;
        window.initAliyunCaptcha!({
          SceneId: scene,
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
  }, [prefix, scene, retry]);

  return (
    <>
      <button key={`${retry}-${failed}`} id="captcha-trigger" type="button" className={className}
        disabled={disabled || (!ready && !failed)} aria-busy={!ready && !failed}
        onClickCapture={failed ? undefined : onClickCapture}
        onClick={failed ? () => {
          setFailed(false);
          setRetry(value => value + 1);
        } : undefined}>
        {failed ? '重试人机验证' : ready ? label : '加载安全验证…'}
      </button>
      <span key={'captcha-' + retry} id="captcha-element" />
    </>
  );
}
