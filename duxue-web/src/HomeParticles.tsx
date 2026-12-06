import { useEffect, useRef } from 'react';

export default function HomeParticles() {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    if (!element || !context) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const formulas = ['F浮 = ρ液 g V排', 'y = ax² + bx + c', 'E = mc²', 'sin²θ + cos²θ = 1', 'a² + b² = c²', 'PV = nRT'];
    let width = 0, height = 0, frame = 0, tick = 0;
    const points = Array.from({ length: 42 }, (_, index) => ({
      x: ((index * 37 + 11) % 100) / 100,
      y: ((index * 23 + 17) % 100) / 100,
    }));
    function draw() {
      context!.clearRect(0, 0, width, height);
      const glow = context!.createRadialGradient(width * .7, height * .35, 0, width * .7, height * .35, width * .6);
      glow.addColorStop(0, 'rgba(86,190,170,.08)');
      glow.addColorStop(1, 'rgba(86,190,170,0)');
      context!.fillStyle = glow;
      context!.fillRect(0, 0, width, height);
      const positions = points.map((point, index) => ({
        x: point.x * width + Math.sin(tick * .18 + index) * 20,
        y: ((point.y * height - tick * (7 + index % 3 * 2)) % height + height) % height,
      }));
      for (const [index, point] of positions.entries()) {
        for (let next = index + 1; next < positions.length; next++) {
          const other = positions[next];
          const distance = Math.hypot(point.x - other.x, point.y - other.y);
          if (distance >= 150) continue;
          context!.beginPath();
          context!.moveTo(point.x, point.y);
          context!.lineTo(other.x, other.y);
          context!.strokeStyle = `rgba(47,102,115,${(1 - distance / 150) * .2})`;
          context!.stroke();
        }
        context!.beginPath();
        context!.arc(point.x, point.y, 1.5 + index % 3 * .6, 0, Math.PI * 2);
        context!.fillStyle = `rgba(38,106,88,${.26 + Math.sin(tick + index) * .12})`;
        context!.fill();
      }
      context!.font = '13px monospace';
      formulas.forEach((formula, index) => {
        context!.fillStyle = `rgba(38,106,88,${.18 + Math.sin(tick * .5 + index) * .06})`;
        const x = ((index * 193 + 40) % Math.max(200, width - 180)) + Math.sin(tick * .2 + index) * 12;
        const y = ((index * 157 + 90 - tick * 5) % height + height) % height;
        context!.fillText(formula, x, y);
      });
    }
    let previousTime = 0;
    function animate(time: number) {
      if (previousTime) tick += Math.min((time - previousTime) / 1000, .05);
      previousTime = time;
      draw();
      frame = requestAnimationFrame(animate);
    }
    function resize() {
      width = window.innerWidth;
      height = window.innerHeight;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      element!.width = width * ratio;
      element!.height = height * ratio;
      context!.setTransform(ratio, 0, 0, ratio, 0, 0);
      draw();
    }
    function updateMotion() {
      cancelAnimationFrame(frame);
      if (motion.matches || document.hidden) draw();
      else {
        previousTime = 0;
        frame = requestAnimationFrame(animate);
      }
    }
    resize();
    updateMotion();
    window.addEventListener('resize', resize);
    motion.addEventListener('change', updateMotion);
    document.addEventListener('visibilitychange', updateMotion);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', resize);
      motion.removeEventListener('change', updateMotion);
      document.removeEventListener('visibilitychange', updateMotion);
    };
  }, []);
  return <canvas className="showcase-particles" ref={canvas} aria-hidden="true" />;
}
