import { FormEvent } from 'react';
import TaskIllustration from './TaskIllustration';

export const APP_DOWNLOAD_URL =
  process.env.NEXT_PUBLIC_APP_DOWNLOAD_URL || 'https://download.duxuelai.xyz/';

type LandingProps = {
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
  onSendCode: () => void;
  onSubmit: () => void;
};

export default function Landing({
  binding, cancel,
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
  onSendCode,
  onSubmit,
}: LandingProps) {
  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    onSubmit();
  }

  return (
    <div className="landing">
      <header className="landing-header">
        <div className="landing-container landing-header-inner">
          <a className="landing-brand" href="#top" aria-label="读学工作台首页">
            <span className="brand-mark" aria-hidden="true">
              读
            </span>
            <span className="brand-name">读学</span>
            <span className="brand-tag">工作台</span>
          </a>
          <nav className="landing-nav" aria-label="首页导航">
            <a
              className="landing-download-pill"
              href={APP_DOWNLOAD_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              <svg
                width="15"
                height="15"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M12 3v12m-5-5 5 5 5-5M4 17v3h16v-3" />
              </svg>
              下载读学 App
            </a>
          </nav>
        </div>
      </header>

      <main id="top">
        <section className="landing-hero">
          <div className="landing-container hero-grid">
            <div className="hero-copy">
              <img
                className="hero-photo"
                src="/images/teaching-desk.webp"
                alt="摊开的几何练习本、透明三角尺与铅笔"
                fetchPriority="high"
              />
              <div className="hero-title">
                <h1>读学教学工作台</h1>
                <p>从一页作业，到一堂课。</p>
              </div>
            </div>
            <div className="auth-column">
              <div className="auth-card">
                {!binding && <div className="auth-tabs" role="tablist" aria-label="账号入口">
                  <button
                    type="button"
                    role="tab" disabled={busy}
                    aria-selected={!register}
                    className={!register ? 'active' : ''}
                    onClick={() => onToggleRegister(false)}
                  >
                    验证码登录
                  </button>
                  <button
                    type="button"
                    role="tab" disabled={busy}
                    aria-selected={register}
                    className={register ? 'active' : ''}
                    onClick={() => onToggleRegister(true)}
                  >
                    注册账号
                  </button>
                </div>}

                <form onSubmit={handleFormSubmit} className="auth-form">
                  <div className="auth-head">
                    <h2>{binding ? '绑定另一种登录方式' : register ? '创建读学账号' : '登录读学工作台'}</h2>
                    <p>邮箱或中国大陆手机号均可使用，与读学 App 共用账号。</p>
                  </div>

                  <label>
                    邮箱或手机号
                    <input
                      type="text" disabled={busy}
                      required
                      autoComplete="username"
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
                      <button
                        type="button"
                        className="code-btn"
                        disabled={busy || wait > 0 || !email}
                        onClick={onSendCode}
                      >
                        {wait ? wait + ' 秒后重发' : '获取验证码'}
                      </button>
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
                  {binding && <button type="button" disabled={busy} onClick={cancel}>返回工作台</button>}
                </form>
              </div>
            </div>
          </div>
        </section>

        <section
          className="landing-container feature-strip"
          aria-label="教学功能"
        >
          {[
            { title: '作业批改', text: '对照原卷，逐题核验', task: 2 },
            { title: '备课出题', text: '从错题生成巩固练习', task: 1 },
            { title: '互动课件', text: '分步演示，投屏讲解', task: 3 },
          ].map(({ title, text, task }) => (
            <article key={title}>
              <TaskIllustration task={task} />
              <div>
                <h2>{title}</h2>
                <p>{text}</p>
              </div>
            </article>
          ))}
        </section>
      </main>

      <footer className="landing-footer">
        <div className="landing-container landing-footer-inner">
          <span>读学 · 教学工作台</span>
          <span>
            <a
              href={APP_DOWNLOAD_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              下载读学 App（Android）
            </a>
          </span>
        </div>
      </footer>
    </div>
  );
}
