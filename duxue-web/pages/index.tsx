import { useEffect, useRef, useState } from 'react';
import { api } from '../src/api';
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
  const tabId = useRef('');
  useEffect(() => {
    tabId.current = crypto.randomUUID();
    api('session')
      .then(() => setReady(true))
      .catch(() => setReady(false));
    const end = () => {
      setReady(false);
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
    setBusy(true);
    setMsg('');
    try {
      if (send) {
        await api('auth/email-code/send', 'POST', { email });
        setCode('');
        setWait(60);
        setMsg('验证码已发送，10 分钟内有效。');
      } else {
        await api(
          'auth/' + (register ? 'register' : 'login'),
          'POST',
          register ? { email, name, code } : { email, code },
        );
        setCode('');
        setReady(true);
        notifyTabs();
      }
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (ready === null) return <main>正在打开工作台…</main>;
  if (ready)
    return (
      <Workspace
        logout={async () => {
          await api('logout', 'POST');
          window.dispatchEvent(new Event('session-ended'));
          notifyTabs();
        }}
      />
    );
  return (
    <div className="login">
      <aside className="cover">
        <strong>读 学</strong>
        <div className="cover-art" aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
        <h1>教师工作台</h1>
        <p>备课创作 · 作业批改 · 互动课件</p>
      </aside>
      <main>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit(false);
          }}
        >
          <small>读学 Guardian</small>
          <h1>{register ? '创建账号' : '欢迎回来'}</h1>
          <p>使用与读学 App 相同的邮箱。</p>
          <label>
            邮箱
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          {register && (
            <label>
              显示名称
              <input
                required
                maxLength={100}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          )}
          <label>
            邮箱验证码
            <span className="row">
              <input
                required
                pattern="[0-9]{6}"
                maxLength={6}
                autoComplete="one-time-code"
                inputMode="numeric"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
              <button
                type="button"
                disabled={busy || wait > 0 || !email}
                onClick={() => submit(true)}
              >
                {wait ? wait + ' 秒后重发' : '获取验证码'}
              </button>
            </span>
          </label>
          <p role="status">{msg}</p>
          <button className="primary wide" disabled={busy}>
            {register ? '注册并进入工作台' : '登录工作台'}
          </button>
          <button
            type="button"
            className="link wide"
            onClick={() => {
              setRegister(!register);
              setMsg('');
            }}
          >
            {register ? '已有账号？登录' : '首次使用？注册账号'}
          </button>
        </form>
      </main>
    </div>
  );
}
