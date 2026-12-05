import { useEffect, useRef, useState } from 'react';
import { api } from '../src/api';
import Landing from '../src/Landing';
import Workspace from '../src/Workspace';

export default function Home() {
  const [ready, setReady] = useState<boolean | null>(null),
    [register, setRegister] = useState(false),
    [email, setEmail] = useState(''),
    [code, setCode] = useState(''),
    [name, setName] = useState(''),
    [msg, setMsg] = useState(''),
    [busy, setBusy] = useState(false),
    [wait, setWait] = useState(0);
  const [binding, setBinding] = useState(false);
  const tabId = useRef('');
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
  async function submit(send: boolean) {
    const value = email.trim();
    const contact = value.includes("@") ? { email: value } : { phone: value };
    setBusy(true);
    setMsg('');
    try {
      if (send) {
        await api('email' in contact ? 'auth/email-code/send' : 'auth/sms-code/send', 'POST', contact);
        setCode('');
        setWait(60);
        setMsg('email' in contact
          ? '验证码已发送至你的邮箱，10 分钟内有效。'
          : `短信验证码已发送至 ${contact.phone.slice(-11, -8)}****${contact.phone.slice(-4)}，10 分钟内有效。`);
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
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (ready === null)
    return (
      <main className="loading-screen">
        <span>正在打开读学工作台…</span>
      </main>
    );
  if (ready && !binding)
    return (
      <Workspace
        bind={() => { setBinding(true); setRegister(false); setEmail(''); setCode(''); setWait(0); setMsg(''); }}
        logout={async () => {
          await api('logout', 'POST');
          window.dispatchEvent(new Event('session-ended'));
          notifyTabs();
        }}
      />
    );
  return (
    <Landing
      binding={binding}
      cancel={() => setBinding(false)}
      register={register}
      email={email}
      code={code}
      name={name}
      msg={msg}
      busy={busy}
      wait={wait}
      onEmailChange={value => {setEmail(value); setCode(''); setWait(0); setMsg('');}}
      onCodeChange={setCode}
      onNameChange={setName}
      onToggleRegister={(next) => {
        setRegister(next);
        setMsg('');
      }}
      onSendCode={() => submit(true)}
      onSubmit={() => submit(false)}
    />
  );
}
