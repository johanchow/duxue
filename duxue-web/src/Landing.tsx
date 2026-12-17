import Image from 'next/image';
import { FormEvent, useEffect, useRef, useState } from 'react';
import CaptchaButton, { type CaptchaConfig } from './CaptchaButton';
import { LanguageToggle, useI18n } from './i18n';
import { GlassRim } from './ui/GlassRim';
import { Sunrise } from './features/landing/Sunrise';
import dynamic from 'next/dynamic';
import { SeasonLab } from './features/landing/SeasonLab';
import { GeometryLesson } from './features/landing/GeometryLesson';
import { BrandLogo } from './ui/BrandLogo';

const GlassLayer = dynamic(() => import('./ui/liquid-glass/glass-layer').then((m) => m.GlassLayer), {
  ssr: false,
});

export const APP_DOWNLOAD_URL =
  process.env.NEXT_PUBLIC_APP_DOWNLOAD_URL || 'https://download.duxuelai.xyz/';

type PromptKey = 'physics' | 'math' | 'chinese' | 'grading';

const PROMPT_SAMPLES: Record<PromptKey, { label: string; text: string }> = {
  physics: {
    label: '物理 · 浮力实验',
    text: '“帮我生成一个可拖动滑块观察浮力与液面高度变化的互动实验页”',
  },
  math: {
    label: '数学 · 二次函数图像',
    text: '“帮我制作一个可调节参数的二次函数课件，观察图像的开口、顶点和对称轴”',
  },
  chinese: {
    label: '语文 · 古诗意境卡片',
    text: '“设计一页可点击展开意象注释与朗读节奏的《山居秋暝》互动诗画”',
  },
  grading: {
    label: '作业 · 批改诊断',
    text: '“上传两页手写作业照片，逐题核验步骤错因并生成同类巩固变式题”',
  },
};

const EN_SAMPLES = {
  physics: {
    label: 'Physics',
    text: 'Make an interactive buoyancy experiment with a slider for the water level.',
  },
  math: {
    label: 'Math',
    text: 'Build an adjustable quadratic graph that shows the vertex and axis of symmetry.',
  },
  chinese: {
    label: 'Poetry',
    text: 'Create an illustrated reading of Autumn Evening in the Mountains with interactive annotations.',
  },
  grading: {
    label: 'Grading',
    text: 'Check each handwritten step in these two pages, explain mistakes and create similar problems.',
  },
};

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
  messageTone: 'success' | 'error';
  busy: boolean;
  wait: number;
  onEmailChange: (value: string) => void;
  onCodeChange: (value: string) => void;
  onNameChange: (value: string) => void;
  onToggleRegister: (next: boolean) => void;
  onStartCaptcha: () => void;
  onSendCode: (token: string) => void;
  onTryPrompt?: (prompt: string) => void;
  onSubmit: () => void;
};

export default function Landing({
  captcha,
  demoVideoUrl,
  binding,
  cancel,
  register,
  email,
  code,
  name,
  msg,
  messageTone,
  busy,
  wait,
  onEmailChange,
  onCodeChange,
  onNameChange,
  onToggleRegister,
  onStartCaptcha,
  onSendCode,
  onTryPrompt,
  onSubmit,
}: LandingProps) {
  const { pick, t, isEn } = useI18n();
  const [authOpen, setAuthOpen] = useState(binding);
  const [videoFailed, setVideoFailed] = useState(false);
  const [promptKey, setPromptKey] = useState<PromptKey>('physics');
  const [effectsAllowed, setEffectsAllowed] = useState(false);
  const [glassEnabled, setGlassEnabled] = useState(true);
  const glass = effectsAllowed && glassEnabled;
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
    const preference = window.matchMedia(
      '(prefers-reduced-motion: reduce), (prefers-reduced-transparency: reduce)',
    );
    const sync = () => setEffectsAllowed(!preference.matches);
    sync();
    preference.addEventListener('change', sync);
    return () => preference.removeEventListener('change', sync);
  }, []);

  // Auth modal focus trap & Escape handler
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
      const first = nodes[0],
        last = nodes[nodes.length - 1];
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

  const activePrompt = (isEn ? EN_SAMPLES : PROMPT_SAMPLES)[promptKey];
  return (
    <div className="showcase" data-glass={glass ? 'on' : 'off'}>
      <GlassRim />
      <div className="showcase-content" inert={visible}>
        <header className="showcase-header">
          <a className="showcase-logo" href="#top" aria-label={pick('知芽首页', 'Zhiya home')}>
            <BrandLogo />
            <strong>{t('brandName')}</strong>
          </a>
          <nav className="showcase-nav-links" aria-label={pick('首页导航', 'Home navigation')}>
            <a href="#explore">{pick('学生答疑', 'Student Q&A')}</a>
            <a href="#workflow">{pick('教师备课', 'Teacher studio')}</a>
            <a href="#family">{pick('家长晚报', 'Family reports')}</a>
            {demoVideoUrl && <a href="#demo">{pick('产品演示', 'Demo')}</a>}
          </nav>
          <div className="showcase-header-actions">
            {effectsAllowed && (
              <button
                type="button"
                className="glass-switch"
                aria-pressed={glass}
                onClick={() => setGlassEnabled((on) => !on)}
              >
                <span aria-hidden="true" />
                {pick('玻璃', 'Glass')}
              </button>
            )}
            <LanguageToggle />
            <button type="button" className="showcase-login" onClick={() => openAuth(false)}>
              {pick('登录', 'Sign In')}
            </button>
            <button type="button" className="showcase-button compact" onClick={() => openAuth(true)}>
              {pick('注册', 'Sign Up')}
            </button>
          </div>
        </header>

        <main>
          <section id="top" className="season-hero">
            <Sunrise motion={effectsAllowed} />
            <div className="showcase-container hero-content">
              <div className="season-copy">
                <h1>
                  {pick('小学至高中教育场景的', 'From primary to high school')}
                  <em>{pick('通用AI智能体', 'A general-purpose AI agent')}</em>
                </h1>
                <p>
                  {pick(
                    '让孩子更独立地学、让老师更高效地教、',
                    'Children learn more independently, teachers teach more efficiently, ',
                  )}
                  <span>{pick('让家长更放心地放手', 'and parents can step back with confidence.')}</span>
                </p>
                <div className="hero-ctas">
                  <a data-glass-host="" className="showcase-button" href="#explore">
                    {glass && <GlassLayer material="tinted" backdrop=".season-hero" />}
                    {pick('体验四季答疑', 'Explore seasons')} <span aria-hidden="true">↗</span>
                  </a>
                  <a data-glass-host="" className="showcase-secondary-btn" href="#workflow">
                    {glass && <GlassLayer backdrop=".season-hero" tint={0.32} blur={1.2} />}
                    <span aria-hidden="true">↘</span> {pick('看高考互动课件', 'Explore geometry')}
                  </a>
                </div>
              </div>
            </div>
            <div data-glass-host="" className="showcase-container audience">
              {glass && <GlassLayer backdrop=".season-hero" tint={0.42} blur={3} swell={false} />}
              {[
                ['explore', pick('孩子', 'Students'), pick('分步提示 · 探究答疑', 'Hints and exploration')],
                ['workflow', pick('老师', 'Teachers'), pick('互动课件 · 作业批改', 'Lessons and grading')],
                ['family', pick('家长', 'Parents'), pick('学习晚报 · 解题记录', 'Evening reports')],
              ].map(([id, role, description], i) => (
                <a key={id} href={'#' + id}>
                  <span className="role-num">0{i + 1}</span>
                  <div>
                    <strong>{role}</strong>
                    <small>{description}</small>
                  </div>
                  <span aria-hidden="true">↘</span>
                </a>
              ))}
            </div>
          </section>
          <SeasonLab />
          <section id="workflow" className="studio chapter">
            <div className="showcase-container story-pair">
              <div className="story-copy">
                <div className="story-label">
                  02　/　{pick('老师 · 互动课件', 'TEACHERS · INTERACTIVE LESSON')}
                </div>
                <h2>
                  {pick('一道高考题，', 'One exam question. ')}
                  <br />
                  {pick('一堂互动课。', 'An interactive lesson.')}
                </h2>
                <p>
                  {pick(
                    '转动四棱锥，分 14 步讲清球心和夹角。',
                    'Rotate the pyramid and work through the 14-step proof.',
                  )}
                </p>
                <small>{pick('2025 年高考数学全国一卷 · 第 17 题', '2025 Gaokao · Paper I, Q17')}</small>
                <button
                  className="showcase-button"
                  onClick={() => {
                    onTryPrompt?.(
                      pick(
                        '四棱锥 P-ABCD 中，PA ⊥ 平面 ABCD，BC ∥ AD，AB ⊥ AD。PA = AB = √2，AD = √3 + 1，BC = 2。制作可旋转课件，证明平面 PAB 与 PAD 垂直、PBCD 外接球球心 O 在底面上，并求 AC 与 PO 夹角余弦。',
                        'Create a rotatable lesson for pyramid P-ABCD, PA perpendicular to base, BC parallel AD, AB perpendicular AD, PA = AB = √2, AD = √3 + 1, BC = 2. Prove PAB perpendicular PAD, locate the circumcenter O of PBCD and calculate the cosine between AC and PO.',
                      ),
                    );
                    openAuth(true);
                  }}
                >
                  {pick('用这道题备课', 'Create this lesson')} ↗
                </button>
              </div>
              <GeometryLesson />
            </div>
            <details className="showcase-container prompt-options">
              <summary>{pick('更多备课与批改示例', 'More teaching and grading prompts')}</summary>
              <div className="lesson-draft">
                <div
                  className="prompt-sim-chips"
                  role="group"
                  aria-label={pick('切换灵感指令', 'Lesson examples')}
                >
                  {(Object.keys(PROMPT_SAMPLES) as PromptKey[]).map((key) => (
                    <button
                      key={key}
                      type="button"
                      aria-pressed={key === promptKey}
                      onClick={() => setPromptKey(key)}
                    >
                      {pick(PROMPT_SAMPLES[key].label, EN_SAMPLES[key].label)}
                    </button>
                  ))}
                </div>
                <p>{activePrompt.text}</p>
                <button
                  type="button"
                  className="showcase-button"
                  onClick={() => {
                    onTryPrompt?.(activePrompt.text.replace(/^[“"]|[”"]$/g, ''));
                    openAuth(true);
                  }}
                >
                  {promptKey === 'grading'
                    ? pick('开始批改', 'Start grading')
                    : pick('立即试做此课件', 'Create this lesson')}{' '}
                  <span aria-hidden="true">↗</span>
                </button>
              </div>
            </details>
          </section>
          <section id="family" className="chapter family-story">
            <div className="showcase-container story-pair">
              <div className="story-copy">
                <div className="story-label">
                  03　/　{pick('家长 · 学习晚报', 'FAMILIES · EVENING REPORT')}
                </div>
                <h2>
                  {pick('少一点陪坐，', 'See the reasoning')}
                  <br />
                  {pick('多一份了解。', 'behind the answer.')}
                </h2>
                <p>
                  {pick(
                    '每晚一份学习记录，分清孩子自己想的和 AI 提示的。',
                    'See the child’s own work alongside AI hints each evening.',
                  )}
                </p>
                <a
                  className="showcase-button"
                  href={APP_DOWNLOAD_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {pick('下载知芽 App', 'Download Zhiya')} ↗
                </a>
              </div>
              <figure className="report-example">
                <Image
                  src="/examples/report.webp"
                  width={390}
                  height={844}
                  alt={pick('知芽 App 家长端的晚间实况和学习过程记录', 'Parent view of the evening report')}
                  unoptimized
                />
                <figcaption>{pick('知芽 App 界面 · 测试数据', 'Zhiya App · Test data')}</figcaption>
              </figure>
            </div>
          </section>
          {demoVideoUrl && (
            <section className="showcase-container film" id="demo">
              <h2>{pick('看知芽怎样备课', 'See a lesson take shape')}</h2>
              {videoFailed ? (
                <p role="status">
                  {pick('视频暂时无法播放，请稍后重试。', 'Video unavailable. Please try again later.')}
                </p>
              ) : (
                <video
                  controls
                  playsInline
                  preload="metadata"
                  aria-label={pick('知芽产品演示', 'Zhiya demo')}
                  src={demoVideoUrl}
                  onError={() => setVideoFailed(true)}
                />
              )}
            </section>
          )}
        </main>
        <footer className="showcase-container story-footer">
          <span>© 2026 {t('brandName')}</span>
          <a href={APP_DOWNLOAD_URL} target="_blank" rel="noopener noreferrer">
            {pick('下载知芽 App', 'Download Zhiya')} ↗
          </a>
          <a href="#top">{pick('回到顶部', 'Back to top')} ↑</a>
        </footer>
      </div>

      {visible && (
        <div className="showcase-auth-backdrop">
          <div
            className="showcase-auth-panel"
            ref={authPanel}
            role="dialog"
            aria-modal="true"
            aria-labelledby="auth-title"
            aria-describedby="auth-description"
          >
            <button
              className="showcase-auth-close"
              aria-label={binding ? '返回工作台' : '关闭登录注册'}
              disabled={busy}
              onClick={() => {
                if (binding) cancel();
                else setAuthOpen(false);
              }}
            >
              <svg
                viewBox="0 0 24 24"
                width="18"
                height="18"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.7"
                aria-hidden="true"
              >
                <path d="m6 6 12 12M18 6 6 18" />
              </svg>
            </button>
            <div className="auth-brand">
              <BrandLogo />
              <div>
                <strong>{t('brandName')}</strong>
                <span>
                  {pick('会互动的课件，会启发的AI伴学', 'Interactive lessons & guided AI tutoring')}
                </span>
              </div>
            </div>
            <form onSubmit={handleFormSubmit} className="auth-form">
              <div className="auth-head">
                <h2 id="auth-title">
                  {binding
                    ? pick('绑定另一种登录方式', 'Link Sign-in Method')
                    : register
                      ? pick('创建知芽账号', 'Create Zhiya Account')
                      : pick('登录知芽工作台', 'Sign In to Zhiya Studio')}
                </h2>
                <p id="auth-description">
                  {binding
                    ? pick(
                        '验证后，将邮箱或手机号绑定到当前账号。',
                        'Verify to link an email or phone number to this account.',
                      )
                    : register
                      ? pick('开启你的 AI 教学与伴学之旅。', 'Start your AI teaching and study journey.')
                      : pick('欢迎回来，继续你的教学灵感。', 'Welcome back.')}
                </p>
              </div>

              <label>
                {pick('邮箱或手机号', 'Email or Phone')}
                <input
                  type="text"
                  disabled={busy}
                  required
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  placeholder={pick('输入邮箱或手机号', 'Enter email or phone')}
                  value={email}
                  onChange={(e) => onEmailChange(e.target.value)}
                />
              </label>

              {register && (
                <label>
                  {pick('显示名称', 'Display Name')}
                  <input
                    disabled={busy}
                    required
                    autoComplete="nickname"
                    maxLength={100}
                    placeholder={pick('如：林老师 / 乐乐妈妈', 'e.g. Ms. Lin / Alex Mom')}
                    value={name}
                    onChange={(e) => onNameChange(e.target.value)}
                  />
                </label>
              )}

              <label>
                {pick('验证码', 'Verification Code')}
                <span className="row auth-code-row">
                  <input
                    disabled={busy}
                    required
                    pattern="[0-9]{6}"
                    maxLength={6}
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    placeholder={pick('6 位数字验证码', '6-digit code')}
                    value={code}
                    onChange={(e) => onCodeChange(e.target.value)}
                  />
                  <CaptchaButton
                    config={captcha}
                    className="code-btn"
                    disabled={busy || wait > 0 || !email.trim()}
                    label={
                      wait ? pick(wait + ' 秒后重发', `Resend (${wait}s)`) : pick('获取验证码', 'Send Code')
                    }
                    onClickCapture={onStartCaptcha}
                    onVerified={onSendCode}
                  />
                </span>
              </label>

              <p className="auth-security-note">
                <svg
                  viewBox="0 0 20 20"
                  width="15"
                  height="15"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.4"
                  aria-hidden="true"
                >
                  <path d="M10 2 3.5 4.5V9c0 4 3 6.5 6.5 8 3.5-1.5 6.5-4 6.5-8V4.5L10 2Z" />
                  <path d="m7 9 2 2 4-4" />
                </svg>
                {pick('安全验证通过后发送验证码', 'Verification code will be sent after security check')}
              </p>

              {msg && (
                <p
                  className={`auth-status auth-status-${messageTone}`}
                  role={messageTone === 'error' ? 'alert' : 'status'}
                >
                  {msg}
                </p>
              )}

              <button className="primary wide auth-submit" disabled={busy}>
                {busy
                  ? pick('正在处理…', 'Processing…')
                  : binding
                    ? pick('确认绑定', 'Confirm Link')
                    : register
                      ? pick('注册并进入工作台', 'Sign Up & Continue')
                      : pick('登录工作台', 'Sign In')}
                <span aria-hidden="true">↗</span>
              </button>
              {binding ? (
                <button type="button" disabled={busy} onClick={cancel}>
                  {pick('返回工作台', 'Back to Workspace')}
                </button>
              ) : (
                <button
                  type="button"
                  className="auth-switch"
                  disabled={busy}
                  onClick={() => onToggleRegister(!register)}
                >
                  {register
                    ? pick('已有账号？去登录', 'Already have an account? Sign in')
                    : pick('没有账号？去注册', 'New here? Create an account')}
                </button>
              )}
              <p className="auth-account-note">
                {pick(
                  '邮箱 / 中国大陆手机号 · 与知芽 App 共用账号',
                  'Email / Phone · Shared with the Zhiya App',
                )}
              </p>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
