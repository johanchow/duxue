import { FormEvent, useEffect, useRef, useState } from 'react';
import CaptchaButton, { type CaptchaConfig } from './CaptchaButton';
import { LanguageToggle, useI18n } from './i18n';
import TaskIllustration from './TaskIllustration';
import { BrandLogo } from './ui/BrandLogo';

export const APP_DOWNLOAD_URL =
  process.env.NEXT_PUBLIC_APP_DOWNLOAD_URL || 'https://download.duxuelai.xyz/';

type PromptKey = 'physics' | 'math' | 'chinese' | 'grading';

const PROMPT_SAMPLES: Record<PromptKey, { label: string; badge: string; text: string }> = {
  physics: {
    label: '物理 · 浮力实验',
    badge: '物理 · 互动实验',
    text: '“帮我生成一个可拖动滑块观察浮力与液面高度变化的互动实验页”',
  },
  math: {
    label: '数学 · 二次函数图像',
    badge: '数学 · 动态函数',
    text: '“帮我制作一个可调节参数的二次函数课件，观察图像的开口、顶点和对称轴”',
  },
  chinese: {
    label: '语文 · 古诗意境卡片',
    badge: '语文 · 启发伴学',
    text: '“设计一页可点击展开意象注释与朗读节奏的《山居秋暝》互动诗画”',
  },
  grading: {
    label: '作业 · 批改诊断',
    badge: '全科 · 批改诊断',
    text: '“上传两页手写作业照片，逐题核验步骤错因并生成同类巩固变式题”',
  },
};

const CHAPTERS = [
  { id: 'top', num: '01', label: '灵动首屏' },
  { id: 'demo', num: '02', label: '产品视频' },
  { id: 'capabilities', num: '03', label: 'AI 引擎' },
  { id: 'workflow', num: '04', label: '开启备课' },
];

const FLOATING_FORMULAS = [
  'F浮 = ρ液 g V排',
  'y = ax² + bx + c',
  'E = mc²',
  'sin²θ + cos²θ = 1',
  'a² + b² = c²',
  'PV = nRT',
  'v = v₀ + at',
  '∑ F = ma',
  '∫ f(x)dx',
  'ΔG = ΔH - TΔS',
  'e^(iπ) + 1 = 0',
  'λ = h / p',
];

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
  captcha, demoVideoUrl, binding, cancel,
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
  const { pick, t } = useI18n();
  const [authOpen, setAuthOpen] = useState(binding);
  const [videoFailed, setVideoFailed] = useState(false);
  const [promptKey, setPromptKey] = useState<PromptKey>('physics');
  const [activeChapter, setActiveChapter] = useState('top');
  const authPanel = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const visible = authOpen || binding;
  const modalState = useRef({ busy, binding, cancel });
  modalState.current = { busy, binding, cancel };

  function openAuth(create: boolean) {
    opener.current = document.activeElement as HTMLElement;
    onToggleRegister(create);
    setAuthOpen(true);
  }

  // Interactive AI particle, constellation & floating formula background canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let rafId = 0;
    const pointer = { x: -9999, y: -9999, active: false };

    type Particle = { x: number; y: number; vx: number; vy: number; r: number; alpha: number; hue: 'primary' | 'tertiary' };
    type FormulaNode = { text: string; x: number; y: number; vy: number; alpha: number; phase: number; drift: number; size: number };
    let particles: Particle[] = [];
    let formulaNodes: FormulaNode[] = [];

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas!.width = Math.floor(width * dpr);
      canvas!.height = Math.floor(height * dpr);
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function createEntities() {
      const count = Math.min(48, Math.max(24, Math.floor((width * height) / 28000)));
      particles = Array.from({ length: count }, (_, idx) => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.32,
        vy: -0.14 - Math.random() * 0.24,
        r: 1.4 + Math.random() * 1.6,
        alpha: 0.18 + Math.random() * 0.24,
        hue: idx % 3 === 0 ? 'tertiary' : 'primary',
      }));
      formulaNodes = FLOATING_FORMULAS.map((text, idx) => {
        const lane = idx % 3;
        const baseX = lane === 0
          ? 28 + Math.random() * Math.max(90, width * 0.22)
          : lane === 1
            ? width * 0.68 + Math.random() * Math.max(80, width * 0.22)
            : width * 0.25 + Math.random() * Math.max(120, width * 0.42);
        return {
          text,
          x: Math.min(Math.max(20, baseX), Math.max(40, width - 160)),
          y: ((idx + 0.3) / FLOATING_FORMULAS.length) * height,
          vy: -0.22 - Math.random() * 0.18,
          alpha: 0.22 + Math.random() * 0.14,
          phase: Math.random() * Math.PI * 2,
          drift: 0.35 + Math.random() * 0.35,
          size: idx % 2 === 0 ? 15 : 13,
        };
      });
    }

    function drawFrame(tick: number) {
      ctx!.clearRect(0, 0, width, height);

      // Subtle dual harmonic waves
      ctx!.save();
      for (let w = 0; w < 2; w++) {
        ctx!.beginPath();
        const baseY = height * (w === 0 ? 0.26 : 0.74);
        const amp = w === 0 ? 24 : 18;
        const freq = w === 0 ? 0.0044 : 0.0034;
        const speed = w === 0 ? 0.012 : -0.01;
        for (let x = 0; x <= width; x += 18) {
          const y = baseY + Math.sin(x * freq + tick * speed + w * 2.1) * amp;
          if (x === 0) ctx!.moveTo(x, y);
          else ctx!.lineTo(x, y);
        }
        ctx!.lineWidth = 1;
        ctx!.strokeStyle = w === 0 ? 'rgba(38, 106, 88, 0.09)' : 'rgba(47, 102, 115, 0.08)';
        ctx!.stroke();

        const dotX = ((tick * (w === 0 ? 1.6 : 1.2) + w * 320) % (width + 80)) - 40;
        const dotY = baseY + Math.sin(dotX * freq + tick * speed + w * 2.1) * amp;
        ctx!.beginPath();
        ctx!.arc(dotX, dotY, 2.8, 0, Math.PI * 2);
        ctx!.fillStyle = w === 0 ? 'rgba(38, 106, 88, 0.36)' : 'rgba(47, 102, 115, 0.32)';
        ctx!.fill();
      }
      ctx!.restore();

      // Soft ambient particles & constellation links
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        if (p.y < -14) p.y = height + 14;
        if (p.x < -14) p.x = width + 14;
        if (p.x > width + 14) p.x = -14;

        let boost = 0;
        if (pointer.active) {
          const pd = Math.hypot(p.x - pointer.x, p.y - pointer.y);
          if (pd < 150) {
            boost = (1 - pd / 150) * 0.22;
            ctx!.beginPath();
            ctx!.moveTo(p.x, p.y);
            ctx!.lineTo(pointer.x, pointer.y);
            ctx!.strokeStyle = `rgba(38, 106, 88, ${(1 - pd / 150) * 0.16})`;
            ctx!.lineWidth = 1;
            ctx!.stroke();
          }
        }

        const rgb = p.hue === 'primary' ? '38, 106, 88' : '47, 102, 115';
        ctx!.beginPath();
        ctx!.arc(p.x, p.y, p.r + boost, 0, Math.PI * 2);
        ctx!.fillStyle = `rgba(${rgb}, ${Math.min(0.55, p.alpha + boost)})`;
        ctx!.fill();

        for (let j = i + 1; j < particles.length; j++) {
          const q = particles[j];
          const dist = Math.hypot(p.x - q.x, p.y - q.y);
          if (dist < 138) {
            ctx!.beginPath();
            ctx!.moveTo(p.x, p.y);
            ctx!.lineTo(q.x, q.y);
            ctx!.strokeStyle = `rgba(38, 106, 88, ${(1 - dist / 138) * 0.13})`;
            ctx!.lineWidth = 0.9;
            ctx!.stroke();
          }
        }
      }

      // Floating STEM formulas (crisp yet unobtrusive)
      for (const f of formulaNodes) {
        f.y += f.vy;
        const swayX = f.x + Math.sin(tick * 0.011 + f.phase) * 16 * f.drift;
        if (f.y < -36) {
          f.y = height + 36;
          f.x = Math.random() * Math.max(180, width - 180);
        }
        const pulse = 0.06 * Math.sin(tick * 0.016 + f.phase);
        const alpha = Math.max(0.18, Math.min(0.42, f.alpha + pulse));
        ctx!.font = `500 ${f.size}px ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace`;
        const metrics = ctx!.measureText(f.text);
        const padX = 9;
        const boxW = metrics.width + padX * 2;
        const boxH = f.size + 10;

        ctx!.fillStyle = `rgba(255, 255, 255, ${alpha * 0.35})`;
        ctx!.strokeStyle = `rgba(38, 106, 88, ${alpha * 0.34})`;
        ctx!.lineWidth = 0.85;
        ctx!.beginPath();
        ctx!.roundRect(swayX - padX, f.y - f.size - 1, boxW, boxH, 999);
        ctx!.fill();
        ctx!.stroke();

        ctx!.fillStyle = `rgba(28, 86, 71, ${alpha})`;
        ctx!.fillText(f.text, swayX, f.y);
      }
    }

    resize();
    createEntities();

    const onResize = () => {
      resize();
      createEntities();
      drawFrame(0);
    };
    const onPointerMove = (e: PointerEvent) => {
      pointer.x = e.clientX;
      pointer.y = e.clientY;
      pointer.active = true;
    };
    const onPointerLeave = () => {
      pointer.active = false;
    };

    window.addEventListener('resize', onResize);
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('pointerleave', onPointerLeave);

    const motionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let tick = 0;
    const isReduced = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const loop = () => {
      if (isReduced()) {
        rafId = 0;
        return;
      }
      tick += 1;
      drawFrame(tick);
      rafId = requestAnimationFrame(loop);
    };
    const syncMotion = () => {
      cancelAnimationFrame(rafId);
      rafId = 0;
      if (!isReduced()) {
        rafId = requestAnimationFrame(loop);
      }
    };
    drawFrame(0);
    syncMotion();
    motionQuery?.addEventListener?.('change', syncMotion);

    return () => {
      cancelAnimationFrame(rafId);
      motionQuery?.removeEventListener?.('change', syncMotion);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerleave', onPointerLeave);
    };
  }, []);

  // GPU-composited, rAF-batched scroll-linked book-flip effect (read-all then write-all)
  useEffect(() => {
    const sections = Array.from(document.querySelectorAll<HTMLElement>('[data-chapter]'));
    if (!sections.length) return;
    const sheets = sections.map((sec) => sec.querySelector<HTMLElement>('.chapter-sheet'));
    const ids = sections.map((sec) => sec.getAttribute('data-chapter') || 'top');
    const motionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let flipRaf = 0;

    function applyFlip() {
      flipRaf = 0;
      const vh = window.innerHeight || 900;
      const reduced = !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      // 1) Batch all layout reads first (zero layout thrashing)
      const tops = sections.map((sec) => sec.getBoundingClientRect().top);

      let currentId = ids[0];
      for (let i = 0; i < tops.length; i++) {
        if (tops[i] <= vh * 0.48) currentId = ids[i];
      }

      // 2) Batch all GPU-only style writes (non-overlapping push-up entrance)
      for (let i = 0; i < sections.length; i++) {
        const sheet = sheets[i];
        if (!sheet) continue;
        if (reduced || i === 0) {
          sheet.style.removeProperty('opacity');
          sheet.style.removeProperty('transform');
          continue;
        }

        const enterRaw = Math.max(0, Math.min(1, (vh - tops[i]) / (vh * 0.88)));
        const enter = 1 - Math.pow(1 - enterRaw, 1.6);

        if (enterRaw >= 0.995) {
          sheet.style.opacity = '1';
          sheet.style.transform = 'none';
        } else {
          const ty = ((1 - enter) * 24).toFixed(1);
          const s = (0.975 + enter * 0.025).toFixed(4);
          const rx = ((1 - enter) * 3.0).toFixed(2);
          sheet.style.opacity = (0.45 + enterRaw * 0.55).toFixed(3);
          sheet.style.transform = `perspective(1400px) translate3d(0, ${ty}px, 0) rotateX(${rx}deg) scale(${s})`;
        }
      }

      setActiveChapter((prev) => (prev === currentId ? prev : currentId));
    }

    function scheduleFlip() {
      if (!flipRaf) flipRaf = requestAnimationFrame(applyFlip);
    }

    applyFlip();
    window.addEventListener('scroll', scheduleFlip, { passive: true });
    window.addEventListener('resize', scheduleFlip, { passive: true });
    motionQuery?.addEventListener?.('change', applyFlip);
    return () => {
      cancelAnimationFrame(flipRaf);
      window.removeEventListener('scroll', scheduleFlip);
      window.removeEventListener('resize', scheduleFlip);
      motionQuery?.removeEventListener?.('change', applyFlip);
    };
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

  const activePrompt = PROMPT_SAMPLES[promptKey];

  return (
    <div className="showcase">
      <canvas ref={canvasRef} className="tech-bg-canvas showcase-particles" aria-hidden="true" />

      {/* Floating Book-Flip Chapter Indicator */}
      <aside className="chapter-nav" aria-label="页面章节">
        {CHAPTERS.map((ch) => {
          const isCurrent = activeChapter === ch.id;
          return (
            <a
              key={ch.id}
              href={`#${ch.id}`}
              className={['chapter-nav-item', isCurrent && 'active'].filter(Boolean).join(' ')}
              aria-current={isCurrent ? 'location' : undefined}
            >
              <span className="chapter-nav-num" aria-hidden="true">{ch.num}</span>
              <span className="chapter-nav-text">{ch.label}</span>
              <span className="chapter-nav-dot" aria-hidden="true" />
            </a>
          );
        })}
      </aside>

      <div className="showcase-content" inert={visible}>
        {/* Sticky Top Site Navigation */}
        <header className="showcase-header">
          <div className="showcase-container showcase-header-inner">
            <a className="showcase-logo" href="#top" aria-label="知芽首页">
              <BrandLogo />
              <strong>知芽</strong>
            </a>

            <nav className="showcase-nav-links" aria-label={pick('首页导航', 'Home navigation')}>
              <a className="showcase-nav-link" href="#demo">{pick('产品演示', 'Demo')}</a>
              <a className="showcase-nav-link" href="#capabilities">{pick('AI 互动引擎', 'Interactive Engine')}</a>
              <a className="showcase-nav-link" href="#workflow">{pick('全学科支持', 'All Subjects')}</a>
            </nav>

            <div className="showcase-header-actions">
              <LanguageToggle />
              <button type="button" className="showcase-login" onClick={() => openAuth(false)}>{pick('登录', 'Sign In')}</button>
              <button type="button" className="showcase-button compact" onClick={() => openAuth(true)}>{pick('注册', 'Sign Up')}</button>
            </div>
          </div>
        </header>

        <main className="chapter-deck">
          {/* Chapter 01: Hero Section */}
          <section id="top" data-chapter="top" className="chapter-section">
            <div className="chapter-sheet chapter-hero ai-grid-bg">
              <div className="showcase-container hero-stage">
              <div className="hero-pill">
                <span className="hero-pill-dot" aria-hidden="true" />
                <span>K12 全学科 AI 对话式课件与教育工作台</span>
              </div>

              <h1 className="hero-slogan">会互动的课件，会启发的AI伴学</h1>

              <p className="hero-subtitle">
                用自然对话把抽象公式与静态教案变成可拖拽、可推演的课堂互动实验，也提供作业批改诊断与启发式伴学，让教更从容、学更主动。
              </p>

              <div className="hero-ctas">
                <button type="button" className="showcase-button" onClick={() => openAuth(true)}>
                  进入 AI 备课工作台 <span aria-hidden="true">↗</span>
                </button>
                <a className="showcase-secondary-btn" href="#demo">
                  <span className="play-badge" aria-hidden="true">▷</span>
                  观看产品演示视频
                </a>
              </div>

              {/* Interactive AI Prompt Simulator Bar */}
              <div className="prompt-simulator">
                <div className="prompt-sim-head">
                  <span className="prompt-sim-title">AI Prompt → 实时互动课件预览</span>
                  <span className="prompt-sim-badge">{activePrompt.badge}</span>
                </div>
                <div className="prompt-sim-body">
                  <p className="prompt-sim-text">{activePrompt.text}</p>
                  <button
                    type="button"
                    className="prompt-sim-cta"
                    onClick={() => {
                      onTryPrompt?.(activePrompt.text.replace(/^[“"]|[”"]$/g, ''));
                      openAuth(true);
                    }}
                  >
                    立即试做此课件
                  </button>
                </div>
                <div className="prompt-sim-chips" role="group" aria-label="切换灵感指令">
                  <span className="prompt-sim-label">切换灵感指令：</span>
                  {(Object.keys(PROMPT_SAMPLES) as PromptKey[]).map((key) => (
                    <button
                      key={key}
                      type="button"
                      className={['prompt-chip', promptKey === key && 'active'].filter(Boolean).join(' ')}
                      aria-pressed={promptKey === key}
                      onClick={() => setPromptKey(key)}
                    >
                      {PROMPT_SAMPLES[key].label}
                    </button>
                  ))}
                </div>
              </div>

              <a href="#demo" className="page-turn-cue">
                <span>向上翻阅下一章 · 产品视频</span>
                <span className="page-turn-arrow" aria-hidden="true">↓</span>
              </a>
            </div>
            </div>
          </section>

          {/* Chapter 02: Dark Tech Product Video Theater */}
          <section id="demo" data-chapter="demo" className="chapter-section">
            <div className="chapter-sheet chapter-video">
              <div className="showcase-container chapter-inner">
              <div className="chapter-head">
                <div>
                  <span className="chapter-num">CHAPTER 02 · 产品实录</span>
                  <h2>产品视频演示</h2>
                  <p>90 秒了解教师如何通过对话生成可交互课堂课件与批改诊断</p>
                </div>
                <span className="chapter-meta-tag">16:9 高清演示 · 支持全屏播放</span>
              </div>

              <div className="video-theater-frame">
                {demoVideoUrl && !videoFailed ? (
                  <video
                    controls
                    playsInline
                    preload="metadata"
                    aria-label="知芽产品演示"
                    src={demoVideoUrl}
                    onError={() => setVideoFailed(true)}
                  />
                ) : (
                  <div className="video-theater-stage dark-grid-bg">
                    <div className="video-telemetry-bar">
                      <span className="telemetry-pill">
                        <i aria-hidden="true" />
                        ZHIYA STUDIO DEMO · 01:32
                      </span>
                      <span className="telemetry-spec">1080P · 60FPS</span>
                    </div>

                    <div className="video-center-copy">
                      <div className="video-play-ring" aria-hidden="true">
                        <svg viewBox="0 0 24 24" width="32" height="32" fill="currentColor">
                          <path d="M8 5v14l11-7z" />
                        </svg>
                      </div>
                      <h3>让教学灵感，跃然课堂</h3>
                      <span role="status">
                        {videoFailed ? '视频暂时无法播放，请稍后刷新重试' : '产品演示视频即将呈现'}
                      </span>
                    </div>

                    <div className="video-timeline" aria-hidden="true">
                      <span>00:00 / 01:32</span>
                      <div className="video-timeline-track"><div className="video-timeline-fill" /></div>
                      <span>互动课件 · 备课出题 · 作业批改</span>
                    </div>
                  </div>
                )}
              </div>

              <a href="#capabilities" className="page-turn-cue">
                <span>向上翻阅下一章 · AI 互动引擎</span>
                <span className="page-turn-arrow" aria-hidden="true">↓</span>
              </a>
            </div>
            </div>
          </section>

          {/* Chapter 03: Asymmetric 12-Col Bento Grid Capabilities */}
          <section id="capabilities" data-chapter="capabilities" className="chapter-section">
            <div className="chapter-sheet chapter-bento">
              <div className="showcase-container chapter-inner">
              <div className="chapter-head">
                <div>
                  <span className="chapter-num">CHAPTER 03 · 核心能力</span>
                  <h2>为什么老师与家长选择知芽</h2>
                  <p>不止于生成静态 PPT，而是打造真正能动手探究、严核验、会启发的教学体验</p>
                </div>
              </div>

              <div className="bento-grid showcase-features">
                <article className="bento-card bento-primary">
                  <div className="bento-card-top">
                    <TaskIllustration task={3} />
                    <span className="bento-tag">互动课件</span>
                  </div>
                  <div className="bento-card-body">
                    <h3>对话即生成交互教具</h3>
                    <p>
                      无需学习复杂动画软件。只需向 AI 描述教学目标，即可自动生成物理实验台、数学函数动态图、几何推演等可实时交互的课堂组件，边讲边改、一键全屏授课。
                    </p>
                  </div>
                  <div className="bento-strip">
                    <span>支持滑块联动 · 猜想模式 · 实时公式代入</span>
                    <strong>100+ 教具模型</strong>
                  </div>
                </article>

                <div className="bento-stack">
                  <article className="bento-card">
                    <div className="bento-card-top">
                      <TaskIllustration task={1} />
                      <span className="bento-tag">备课出题</span>
                    </div>
                    <h3>微专题教案与自验变式题</h3>
                    <p>
                      从一个教学目标出发，自动组织结构化讲义与分层练习，并经独立核验保障题目与解答准确可靠。
                    </p>
                  </article>

                  <article className="bento-card">
                    <div className="bento-card-top">
                      <TaskIllustration task={2} />
                      <span className="bento-tag">作业批改</span>
                    </div>
                    <h3>原卷对照批改与启发伴学</h3>
                    <p>
                      上传作业照片逐题核验步骤与错因，低置信度诚实标明待复核；一键从错题派生讲解课件与巩固练习。
                    </p>
                  </article>
                </div>
              </div>

              <a href="#workflow" className="page-turn-cue">
                <span>向上翻阅下一章 · 开启备课</span>
                <span className="page-turn-arrow" aria-hidden="true">↓</span>
              </a>
            </div>
            </div>
          </section>

          {/* Chapter 04: Bottom CTA & App Companion */}
          <section id="workflow" data-chapter="workflow" className="chapter-section">
            <div className="chapter-sheet chapter-cta">
              <div className="showcase-container chapter-inner">
              <div className="cta-banner">
                <div className="cta-copy">
                  <span className="chapter-num">CHAPTER 04 · 双端协同</span>
                  <h2>准备好开启下一堂灵动好课了吗？</h2>
                  <p>
                    桌面工作台助老师与家长高效备课批改；孩子在知芽 App 里通过启发式答疑独立思考与自由创作，每晚交付客观成长报告。
                  </p>
                </div>
                <div className="cta-actions">
                  <button type="button" className="showcase-secondary-btn" onClick={() => openAuth(false)}>
                    已有账号登录
                  </button>
                  <button type="button" className="showcase-button" onClick={() => openAuth(true)}>
                    免费注册体验 <span aria-hidden="true">↗</span>
                  </button>
                  <a
                    className="showcase-outline"
                    href={APP_DOWNLOAD_URL}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    下载知芽 App <span aria-hidden="true">↗</span>
                  </a>
                </div>
              </div>
            </div>
            </div>
          </section>
        </main>

        {/* Minimal Footer */}
        <footer className="showcase-footer">
          <div className="showcase-container showcase-footer-inner">
            <span className="footer-copy">© 2026 知芽 · 会互动的课件，会启发的AI伴学</span>
            <div className="footer-links">
              <a href="#top">回到顶部</a>
              <a href="#demo">产品视频</a>
              <a href={APP_DOWNLOAD_URL} target="_blank" rel="noopener noreferrer">下载知芽 App</a>
            </div>
          </div>
        </footer>
      </div>

      {visible && (
        <div className="showcase-auth-backdrop">
          <div className="showcase-auth-panel" ref={authPanel} role="dialog" aria-modal="true" aria-labelledby="auth-title" aria-describedby="auth-description">
            <button className="showcase-auth-close" aria-label={binding ? '返回工作台' : '关闭登录注册'} disabled={busy}
              onClick={() => { if (binding) cancel(); else setAuthOpen(false); }}>
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
            </button>
            <div className="auth-brand">
              <BrandLogo />
              <div><strong>{t('brandName')}</strong><span>{pick('会互动的课件，会启发的AI伴学', 'Interactive lessons & guided AI tutoring')}</span></div>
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
                    ? pick('验证后，将邮箱或手机号绑定到当前账号。', 'Verify to link an email or phone number to this account.')
                    : register
                      ? pick('开启你的 AI 教学与伴学之旅。', 'Start your AI teaching and study journey.')
                      : pick('欢迎回来，继续你的教学灵感。', 'Welcome back.')}
                </p>
              </div>

              <label>
                {pick('邮箱或手机号', 'Email or Phone')}
                <input
                  type="text" disabled={busy}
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
                  <CaptchaButton config={captcha} className="code-btn"
                    disabled={busy || wait > 0 || !email.trim()}
                    label={wait ? pick(wait + ' 秒后重发', `Resend (${wait}s)`) : pick('获取验证码', 'Send Code')}
                    onClickCapture={onStartCaptcha} onVerified={onSendCode} />
                </span>
              </label>

              <p className="auth-security-note">
                <svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><path d="M10 2 3.5 4.5V9c0 4 3 6.5 6.5 8 3.5-1.5 6.5-4 6.5-8V4.5L10 2Z" /><path d="m7 9 2 2 4-4" /></svg>
                {pick('安全验证通过后发送验证码', 'Verification code will be sent after security check')}
              </p>

              {msg && (
                <p className={`auth-status auth-status-${messageTone}`} role={messageTone === 'error' ? 'alert' : 'status'}>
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
                <button type="button" disabled={busy} onClick={cancel}>{pick('返回工作台', 'Back to Workspace')}</button>
              ) : (
                <button
                  type="button"
                  className="auth-switch"
                  disabled={busy}
                  onClick={() => onToggleRegister(!register)}
                >
                  {register ? pick('已有账号？去登录', 'Already have an account? Sign in') : pick('没有账号？去注册', 'New here? Create an account')}
                </button>
              )}
              <p className="auth-account-note">{pick('邮箱 / 中国大陆手机号 · 与知芽 App 共用账号', 'Email / Phone · Shared with the Zhiya App')}</p>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
