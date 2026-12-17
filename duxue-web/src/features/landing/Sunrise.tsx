import { useEffect, useRef } from 'react';

// The landscape doubles as the glass backdrop. Its geometry depends only on size.
function paint(ctx: CanvasRenderingContext2D, w: number, h: number, t: number, compact: boolean) {
  const sx = w * (compact ? 0.57 : 0.747);
  const horizon = h * (compact ? 0.66 : 0.62);
  const r = Math.min(w * (compact ? 0.165 : 0.0825), h * 0.145);
  const sy = horizon - r * (0.12 + t * 0.72);
  const sky = ctx.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, '#f9f8f5');
  sky.addColorStop(0.32, '#fbf3ea');
  sky.addColorStop(0.6, '#ffdeb9');
  sky.addColorStop(1, '#afa9e6');
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);
  const glow = ctx.createRadialGradient(sx, sy, r * 0.7, sx, sy, r * 3.35);
  glow.addColorStop(0, '#fff6d1');
  glow.addColorStop(0.5, '#ffb36a64');
  glow.addColorStop(1, '#ffd1b100');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);
  const sun = ctx.createLinearGradient(0, sy - r, 0, sy + r);
  sun.addColorStop(0, '#ff994c');
  sun.addColorStop(0.76, '#ffd8a2');
  sun.addColorStop(1, '#fff8ca');
  ctx.fillStyle = sun;
  ctx.beginPath();
  ctx.arc(sx, sy, r, 0, 2 * Math.PI);
  ctx.fill();

  // Soft bands of morning mist, cut through by narrow ridgelines.
  const ridges = [
    [0.26, 0.65, 0.47, 0.88, 0.38, 0.47, 1.06, 0.59, 0.32, 0.12, 0.38, 0.96, 0.82],
    [0.17, 0.58, 0.28, 0.61, 0.75, 0.28, 0.41, 0.64, 0.36, -0.13, 0.14, 0.63, 0.38],
    [0.05, 0.41, 0.52, 0.26, -0.09, 0.23, 0.45, 0.15, -0.11, -0.31, 0.06, 0.24, 0.52],
    [-0.32, -0.09, 0.12, -0.23, -0.45, -0.11, 0.01, -0.18, -0.48, -0.57, -0.38, 0.01, 0.25],
    [-0.58, -0.31, -0.25, -0.56, -0.34, -0.63, -0.84, -0.74, -0.69, -0.86, -0.62, -0.42, -0.29],
  ];
  const tones = ['#e6c5cb', '#c5bde4', '#a19fdd', '#787aca', '#5054a9'];
  for (const [i, peaks] of ridges.entries()) {
    const y = horizon;
    const fill = ctx.createLinearGradient(0, y - r * 1.1 + i * r * 0.38, 0, y + r * (0.48 + i * 0.35));
    fill.addColorStop(0, tones[i]);
    fill.addColorStop(0.5, tones[i]);
    fill.addColorStop(1, i === 4 ? '#807ecc' : '#f6e7ea');
    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let x = 0; x <= w + 3; x += 2) {
      // Frame the valley under the sun while preserving the wide ridge shapes.
      const u = compact ? 0.55 + (10.9 * x) / w : 5.8 + (5.65 * (x / w - 0.45)) / 0.55;
      const j = Math.floor(u),
        f = u - j,
        k = f * f * (3 - 2 * f);
      const z = peaks[j] * (1 - k) + peaks[j + 1] * k;
      const grain = 0.021 * Math.sin(14 * u + i) + 0.007 * Math.sin(29 * u) + 0.003 * Math.sin(67 * u);
      ctx.lineTo(x, y - (z + grain) * r);
    }
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    const dawn = ctx.createLinearGradient(sx - r * 3, 0, sx + r * 3, 0);
    dawn.addColorStop(0, '#fff0ce00');
    dawn.addColorStop(0.5, '#fff1c9a8');
    dawn.addColorStop(1, '#fff0ce00');
    ctx.strokeStyle = dawn;
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }
  const haze = ctx.createLinearGradient(0, horizon - r * 0.38, 0, h);
  haze.addColorStop(0, '#fff8f000');
  haze.addColorStop(0.51, '#d8dafe1c');
  haze.addColorStop(1, '#eeedff');
  ctx.fillStyle = haze;
  ctx.fillRect(0, 0, w, h);
  const veil = compact ? ctx.createLinearGradient(0, 0, 0, h) : ctx.createLinearGradient(0, 0, w * 0.703, 0);
  veil.addColorStop(0, '#f9f8f5');
  veil.addColorStop(compact ? 0.34 : 0.23, '#f9f8f5f5');
  veil.addColorStop(0.67, compact ? '#f9f8f500' : '#f9f8f599');
  veil.addColorStop(1, '#f9f8f500');
  ctx.fillStyle = veil;
  ctx.fillRect(0, 0, w, h);
  // Keep the dust fixed even during sunrise.
  for (let i = 1; i <= 55; i++) {
    const fx = (i * 0.618034) % 1,
      fy = (i * 0.414214) % 1;
    const px = sx + r * (fx - 0.5) * 6,
      py = horizon - r * 0.84 + r * (fy - 0.48) * 3.4 - 6;
    ctx.fillStyle = i % 3 ? '#fffbdf99' : '#ffffffda';
    ctx.beginPath();
    ctx.arc(px, py, 0.65 + (i % 4) * 0.36, 0, 2 * Math.PI);
    ctx.fill();
  }
}

// Offsets are in wingspans. The smaller birds lag the leader's wingbeat.
const formation = [
  [0, 0, 1, 0],
  [-1.28, -0.73, 0.72, 0.38],
  [-1.86, 0.34, 0.55, 0.81],
];

function paintBirds(ctx: CanvasRenderingContext2D, w: number, h: number, seconds: number) {
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = '#494989';
  const span = Math.min(w * 0.061, 44);
  // Stagger the passes so the next flock arrives before the last one leaves.
  for (const offset of [0, 0.5]) {
    const progress = (seconds / 24 + 0.29 + offset) % 1;
    const distance = offset ? 0.61 : 1;
    const x = w * progress;
    const y = h * (0.68 - offset * 0.64 - 0.22 * Math.sin(progress * Math.PI * 1.65));
    const fade = Math.min(1, progress * 6, (1 - progress) * 6);
    for (const [behind, above, size, delay] of formation) {
      const time = seconds + delay;
      // Four beats followed by a glide. The wingtip trails the shoulder.
      const cycle = (time % 3.6) / 2.6;
      const envelope = cycle < 1 ? Math.sin(Math.PI * cycle) : 0;
      const phase = cycle * Math.PI * 8;
      const tip = -0.31 - 0.57 * envelope * Math.sin(phase - 0.55);
      const elbow = -0.24 - 0.22 * envelope * Math.sin(phase);
      const reach = 1 - 0.24 * Math.abs(tip);
      const length = span * size * distance * 0.5;
      ctx.save();
      ctx.globalAlpha = fade * (offset ? 0.56 : 0.92);
      ctx.translate(
        x + behind * span * distance,
        y + above * span * distance + length * 0.11 * Math.sin(phase),
      );
      ctx.rotate(-0.19 + 0.09 * Math.sin(time * 0.9));
      ctx.scale(length, length);
      // Taper each wing to a point, keeping the body between the two roots.
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(0, 0.08);
        ctx.quadraticCurveTo(side * 0.43, elbow + 0.05, side * reach, tip);
        ctx.quadraticCurveTo(side * 0.44, elbow - 0.19, 0, -0.08);
        ctx.fill();
      }
      ctx.restore();
    }
  }
}

export function Sunrise({ motion }: { motion: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const flock = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const birds = flock.current!;
    const ctx = canvas.getContext('2d');
    const birdCtx = birds.getContext('2d');
    if (!ctx || !birdCtx) return;
    const hosts = canvas.parentElement!.querySelectorAll('[data-glass-host]');
    let frame = 0;
    let visible = true;
    let lastFlight = -Infinity;
    let landscapeDirty = true;
    const start = performance.now();

    function request() {
      if (!frame && visible && !document.hidden) frame = requestAnimationFrame(draw);
    }
    function draw(now: number) {
      frame = 0;
      if (!visible || document.hidden) return;
      const elapsed = Math.max(0, now - start);
      if (landscapeDirty) {
        const progress = motion ? Math.min(1, elapsed / 2400) : 1;
        paint(
          ctx!,
          canvas.clientWidth,
          canvas.clientHeight,
          1 - (1 - progress) ** 3,
          window.matchMedia('(max-width: 760px)').matches,
        );
        for (const el of hosts) el.dispatchEvent(new Event('glass-measure'));
        landscapeDirty = progress < 1;
      }
      if (now - lastFlight >= 1000 / 30) {
        paintBirds(birdCtx!, birds.clientWidth, birds.clientHeight, motion ? elapsed / 1000 : 0);
        lastFlight = now;
      }
      if (motion) request();
    }
    const resize = new ResizeObserver(() => {
      const dpr = Math.min(devicePixelRatio, 1.5);
      for (const layer of [canvas, birds]) {
        layer.width = Math.round(layer.clientWidth * dpr);
        layer.height = Math.round(layer.clientHeight * dpr);
        layer.getContext('2d')!.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
      landscapeDirty = true;
      lastFlight = -Infinity;
      request();
    });
    resize.observe(canvas);
    resize.observe(birds);
    const view = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) request();
    });
    view.observe(canvas);
    document.addEventListener('visibilitychange', request);
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      view.disconnect();
      document.removeEventListener('visibilitychange', request);
    };
  }, [motion]);
  return (
    <>
      <canvas ref={ref} className="sunrise" aria-hidden="true" />
      <canvas ref={flock} className="sunrise-flock" aria-hidden="true" />
    </>
  );
}
