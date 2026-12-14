import { BrandLogo } from '../src/ui/BrandLogo';
import type { GetServerSideProps } from 'next';
import type { CaptchaConfig } from '../src/CaptchaButton';
import { resolveCaptchaConfig } from '../src/lib/captcha-config';
import { useEffect, useRef, useState } from 'react';
import { api } from '../src/api';
import { useI18n } from '../src/i18n';
import Landing from '../src/Landing';
import Workspace from '../src/Workspace';

export const getServerSideProps: GetServerSideProps<{ captcha: CaptchaConfig; demoVideoUrl: string }> = async () => ({
  props: {
    demoVideoUrl: process.env.HOME_DEMO_VIDEO_URL || '',
    captcha: resolveCaptchaConfig(process.env, 'web'),
  },
});

export default function Home({
  captcha,
  demoVideoUrl,
  initialThreadId = '',
}: {
  captcha: CaptchaConfig;
  demoVideoUrl: string;
  initialThreadId?: string;
}) {
  const { pick } = useI18n();
  const [ready, setReady] = useState<boolean | null>(null),
    [register, setRegister] = useState(false),
    [email, setEmail] = useState(''),
    [code, setCode] = useState(''),
    [name, setName] = useState(''),
    [msg, setMsg] = useState(''),
    [busy, setBusy] = useState(false),
    [wait, setWait] = useState(0);
  const [initialPrompt, setInitialPrompt] = useState('');
  const [messageTone, setMessageTone] = useState<'success' | 'error'>('success');
  const [binding, setBinding] = useState(false);
  const tabId = useRef('');
  const captchaContact = useRef('');
  const sending = useRef(false);
  useEffect(() => {
    tabId.current = crypto.randomUUID();
    api('session')
      .then(() => setReady(true))
      .catch(() => setReady(false));
    const end = () => {
      setReady(false);
      setBinding(false);
      setRegister(false);
      setCode('');
      setEmail('');
      setName('');
      setMsg('');
      setWait(0);
    };
    const channel = new BroadcastChannel('duxue-guardian-auth');
    channel.onmessage = (event) => {
      if (event.data !== tabId.current) window.location.reload();
    };
    window.addEventListener('session-ended', end);
    return () => {
      channel.close();
      window.removeEventListener('session-ended', end);
    };
  }, []);
  useEffect(() => {
    if (wait) {
      const timer = setTimeout(() => setWait(wait - 1), 1000);
      return () => clearTimeout(timer);
    }
  }, [wait]);
  function notifyTabs() {
    const channel = new BroadcastChannel('duxue-guardian-auth');
    channel.postMessage(tabId.current);
    channel.close();
  }
  async function submit(token?: string) {
    const value = email.trim();
    const contact = value.includes("@") ? { email: value } : { phone: value };
    if (sending.current || (token && (!value || captchaContact.current !== value))) return;
    captchaContact.current = '';
    sending.current = true;
    setBusy(true);
    setMsg('');
    try {
      if (token) {
        await api('email' in contact ? 'auth/email-code/send' : 'auth/sms-code/send', 'POST', { ...contact, captcha_scene: 'web', captcha_token: token });
        setCode('');
        setWait(60);
        setMessageTone('success');
        setMsg('email' in contact
          ? pick('验证码已发送至你的邮箱，10 分钟内有效。', 'Verification code sent to your email (valid for 10 minutes).')
          : pick(
              `短信验证码已发送至 ${contact.phone.slice(-11, -8)}****${contact.phone.slice(-4)}，10 分钟内有效。`,
              `SMS verification code sent to ${contact.phone.slice(-11, -8)}****${contact.phone.slice(-4)} (valid for 10 minutes).`,
            ));
      } else {
        await api(
          binding ? 'auth/contact/bind' : 'auth/' + (register ? 'register' : 'login'),
          'POST',
          register && !binding ? { ...contact, name, code } : { ...contact, code },
        );
        setCode('');
        setBinding(false);
        setReady(true);
        notifyTabs();
      }
    } catch (e) {
      setMessageTone('error');
      setMsg((e as Error).message);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }
  if (ready === null)
    return (
      <main className="loading-screen">
        <BrandLogo />
        <span>{pick('正在打开知芽工作台…', 'Opening Zhiya Studio…')}</span>
      </main>
    );
  if (ready && !binding)
    return (
      <Workspace
        initialPrompt={initialPrompt}
        initialThreadId={initialThreadId}
        bind={() => { setBinding(true); setRegister(false); setEmail(''); setCode(''); setWait(0); setMsg(''); }}
        logout={async () => {
          await api('logout', 'POST');
          if (window.location.pathname !== '/') window.history.replaceState(null, '', '/');
          window.dispatchEvent(new Event('session-ended'));
          notifyTabs();
        }}
      />
    );
  return (
    <Landing
      captcha={captcha}
      demoVideoUrl={demoVideoUrl}
      binding={binding}
      cancel={() => setBinding(false)}
      register={register}
      email={email}
      code={code}
      name={name}
      msg={msg}
      messageTone={messageTone}
      busy={busy}
      wait={wait}
      onEmailChange={value => {captchaContact.current = ''; setEmail(value); setCode(''); setWait(0); setMsg('');}}
      onCodeChange={setCode}
      onNameChange={setName}
      onToggleRegister={(next) => {
        setRegister(next);
        setMsg('');
      }}
      onStartCaptcha={() => { captchaContact.current = email.trim(); }}
      onSendCode={submit}
      onTryPrompt={setInitialPrompt}
      onSubmit={() => submit()}
    />
  );
}
