import { FormEvent, useEffect, useRef, useState } from 'react';
import CaptchaButton, { type CaptchaConfig } from './CaptchaButton';
import TaskIllustration from './TaskIllustration';

export const APP_DOWNLOAD_URL =
  process.env.NEXT_PUBLIC_APP_DOWNLOAD_URL || 'https://download.duxuelai.xyz/';

type LandingProps = {
  captcha: CaptchaConfig;
  demoVideoUrl: string;
  binding: boolean;
  cancel: () => void;
  register: boolean;
  email: string;
  code: string;
  name: string;
  msg: string;
  busy: boolean;
  wait: number;
  onEmailChange: (value: string) => void;
  onCodeChange: (value: string) => void;
  onNameChange: (value: string) => void;
  onToggleRegister: (next: boolean) => void;
  onStartCaptcha: () => void;
  onSendCode: (token: string) => void;
  onSubmit: () => void;
};

export default function Landing({
  captcha, demoVideoUrl, binding, cancel,
  register,
  email,
  code,
  name,
  msg,
  busy,
  wait,
  onEmailChange,
  onCodeChange,
  onNameChange,
  onToggleRegister,
  onStartCaptcha,
  onSendCode,
  onSubmit,
}: LandingProps) {
  const [authOpen, setAuthOpen] = useState(binding);
  const [videoFailed, setVideoFailed] = useState(false);
  const authPanel = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const visible = authOpen || binding;
  const modalState = useRef({ busy, binding, cancel });
  modalState.current = { busy, binding, cancel };

  function openAuth(create: boolean) {
    opener.current = document.activeElement as HTMLElement;
    onToggleRegister(create);
    setAuthOpen(true);
  }

  useEffect(() => {
    if (!visible) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    authPanel.current?.querySelector<HTMLInputElement>('input')?.focus();
    function keyboard(event: KeyboardEvent) {
      if (event.key === 'Escape' && !modalState.current.busy) {
        if (modalState.current.binding) modalState.current.cancel();
        else setAuthOpen(false);
      }
      if (event.key !== 'Tab') return;
      const nodes = authPanel.current?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), a[href]',
      );
      if (!nodes?.length) return;
      const first = nodes[0], last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener('keydown', keyboard);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener('keydown', keyboard);
      opener.current?.focus();
    };
  }, [visible]);

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    onSubmit();
  }

  return (
    <div className="showcase">
      <div className="showcase-content" inert={visible}>
        <header className="showcase-header">
          <a className="showcase-logo" href="#top" aria-label="读学首页">
            <span>读</span>读学
          </a>
          <nav aria-label="首页导航">
            <a className="showcase-nav-link" href="#capabilities">产品功能</a>
            <a className="showcase-nav-link" href="#demo">产品演示</a>
            <button className="showcase-login" onClick={() => openAuth(false)}>登录</button>
            <button className="showcase-button compact" onClick={() => openAuth(true)}>注册 <span aria-hidden="true">↗</span></button>
          </nav>
        </header>

        <main id="top">
          <section className="showcase-hero">
            <div className="showcase-intro">
              <p className="showcase-eyebrow">读学 · AI 教育工作台</p>
              <h1 aria-label="会互动的课件，会启发的AI伴学">
                <span>会互动的课件，</span>
                <span className="showcase-gradient">会启发的AI伴学</span>
              </h1>
              <p className="showcase-description">把教学灵感，变成生动课堂。<br />用 AI 做课件、备好课、改作业，陪孩子思考与探索。</p>
              <div className="showcase-actions">
                <button className="showcase-button" onClick={() => openAuth(true)}>开始使用 <span aria-hidden="true">↗</span></button>
                <a className="showcase-watch" href="#demo"><span aria-hidden="true">▷</span> 观看产品演示</a>
              </div>
            </div>
            <div className="knowledge-scene" aria-hidden="true">
              <div className="knowledge-grid" />
              <div className="knowledge-orbit orbit-one" />
              <div className="knowledge-orbit orbit-two" />
              <div className="knowledge-orbit orbit-three" />
              <div className="knowledge-core"><span>读</span></div>
              <div className="knowledge-note note-formula"><small>探索，从一个问题开始</small><strong>E = mc²</strong><span className="formula-line" /></div>
              <div className="knowledge-note note-lesson"><i>✧</i><span>把抽象，变直观</span><div className="knowledge-bars"><b /><b /><b /><b /><b /></div></div>
              <div className="knowledge-note note-question"><span>如果换一种思路呢？</span><i>↗</i></div>
              <div className="knowledge-caption">每一份好奇，都有新的可能</div>
            </div>
          </section>

          <section id="demo" className="showcase-demo">
            <div className="showcase-section-head">
              <div><p className="showcase-eyebrow">看见 AI 如何帮助教学</p><h2>从一个想法，到一堂好课</h2></div>
              <p>把需求说出来，让灵感呈现出来。</p>
            </div>
            <div className="showcase-video">
              {demoVideoUrl && !videoFailed ? (
                <video controls playsInline preload="metadata" aria-label="读学产品演示"
                  src={demoVideoUrl} onError={() => setVideoFailed(true)} />
              ) : (
                <div className="showcase-video-poster">
                  <div className="video-poster-orb" aria-hidden="true" />
                  <span className="video-poster-word" aria-hidden="true">读学</span>
                  <div className="video-poster-copy">
                    <p>一段演示，走进读学</p>
                    <h3>让教学灵感<br />跃然眼前。</h3>
                    <span role="status">{videoFailed ? '视频暂时无法播放，请稍后刷新重试' : '产品演示视频即将呈现'}</span>
                  </div>
                  <div className="video-poster-topics"><span>互动课件</span><span>备课出题</span><span>作业批改</span></div>
                </div>
              )}
            </div>
          </section>

          <section id="capabilities" className="showcase-capabilities">
            <div className="showcase-section-head"><div><p className="showcase-eyebrow">给教学，多一点可能</p><h2>少一点重复，多一点启发</h2></div></div>
            <div className="showcase-features">
              {[
                { title: '知识，动起来', tag: '互动课件', text: '把抽象概念变成可探索的互动演示。边讲边改，全屏授课。', task: 3 },
                { title: '备课，有思路', tag: '备课出题', text: '从一个教学目标出发，组织讲义、课堂练习与变式题。', task: 1 },
                { title: '批改，看得清', tag: '作业批改', text: '对照原卷逐题核验，从错题继续生成讲解与巩固练习。', task: 2 },
              ].map(({ title, tag, text, task }) => (
                <article key={tag}><TaskIllustration task={task} /><span className="showcase-feature-tag">{tag}</span><h3>{title}</h3><p>{text}</p></article>
              ))}
            </div>
          </section>

          <section className="showcase-family">
            <div><p className="showcase-eyebrow">从课堂，延伸到每一次好奇</p><h2>启发思考，也陪伴成长</h2><p>孩子在读学 App 里提问、探索与创作，<br />家长通过学习报告，了解每一步成长。</p></div>
            <a className="showcase-outline" href={APP_DOWNLOAD_URL} target="_blank" rel="noopener noreferrer">下载读学 App <span aria-hidden="true">↗</span></a>
          </section>
          <section className="showcase-end"><h2>下一次教学灵感，从这里开始</h2><button className="showcase-button" onClick={() => openAuth(true)}>开始使用读学 <span aria-hidden="true">↗</span></button></section>
        </main>
        <footer className="showcase-footer"><a className="showcase-logo" href="#top"><span>读</span>读学</a><p>会互动的课件，会启发的AI伴学</p><a href={APP_DOWNLOAD_URL} target="_blank" rel="noopener noreferrer">下载读学 App</a></footer>
      </div>

      {visible && (
        <div className="showcase-auth-backdrop">
          <div className="showcase-auth-panel" ref={authPanel} role="dialog" aria-modal="true" aria-labelledby="auth-title">
            <button className="showcase-auth-close" aria-label={binding ? '返回工作台' : '关闭登录注册'} disabled={busy}
              onClick={() => { if (binding) cancel(); else setAuthOpen(false); }}>×</button>
                <form onSubmit={handleFormSubmit} className="auth-form">
                  <div className="auth-head">
                    <h2 id="auth-title">{binding ? '绑定另一种登录方式' : register ? '创建读学账号' : '登录读学工作台'}</h2>
                    <p>邮箱或中国大陆手机号均可使用，与读学 App 共用账号。</p>
                  </div>

                  <label>
                    邮箱或手机号
                    <input
                      type="text" disabled={busy}
                      required
                      autoComplete="username"
                      autoCapitalize="none"
                      spellCheck={false}
                      placeholder="输入邮箱或手机号"
                      value={email}
                      onChange={(e) => onEmailChange(e.target.value)}
                    />
                  </label>

                  {register && (
                    <label>
                      显示名称
                      <input
                        required
                        maxLength={100}
                        placeholder="如：林老师 / 乐乐妈妈"
                        value={name}
                        onChange={(e) => onNameChange(e.target.value)}
                      />
                    </label>
                  )}

                  <label>
                    验证码
                    <span className="row">
                      <input
                        required
                        pattern="[0-9]{6}"
                        maxLength={6}
                        autoComplete="one-time-code"
                        inputMode="numeric"
                        placeholder="6 位数字验证码"
                        value={code}
                        onChange={(e) => onCodeChange(e.target.value)}
                      />
                      <CaptchaButton config={captcha} className="code-btn"
                        disabled={busy || wait > 0 || !email.trim()}
                        label={wait ? wait + ' 秒后重发' : '获取验证码'}
                        onClickCapture={onStartCaptcha} onVerified={onSendCode} />
                    </span>
                  </label>

                  {msg && (
                    <p className="auth-status" role="status">
                      {msg}
                    </p>
                  )}

                  <button className="primary wide auth-submit" disabled={busy}>
                    {binding ? '确认绑定' : register ? '注册并进入工作台' : '登录工作台'}
                  </button>
                  {binding ? (
                    <button type="button" disabled={busy} onClick={cancel}>返回工作台</button>
                  ) : (
                    <button
                      type="button"
                      className="auth-switch"
                      disabled={busy}
                      onClick={() => onToggleRegister(!register)}
                    >
                      {register ? '已有账号？去登录' : '没有账号？去注册'}
                    </button>
                  )}
                </form>
          </div>
        </div>
      )}
    </div>
  );
}
