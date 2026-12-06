import { useEffect, useRef, useState } from 'react';

export function useHomeChapters() {
  const main = useRef<HTMLElement>(null);
  const [chapter, setChapter] = useState('top');
  useEffect(() => {
    const sections = Array.from(main.current?.querySelectorAll<HTMLElement>('.showcase-chapter') || []);
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    function update() {
      frame = 0;
      const height = window.innerHeight;
      let current = 'top';
      for (const section of sections) {
        const rect = section.getBoundingClientRect();
        if (rect.top < height * .45) current = section.dataset.chapter || 'top';
        const sheet = section.querySelector<HTMLElement>('.chapter-sheet');
        if (!sheet) continue;
        const entering = Math.max(0, Math.min(1, (rect.top - 68) / height));
        const leaving = Math.max(0, Math.min(1, -rect.bottom / height));
        const progress = motion.matches ? 0 : entering;
        sheet.style.transform = `perspective(1800px) translateY(${progress * 55}px) rotateX(${progress * -9}deg) scale(${1 - progress * .025})`;
        sheet.style.opacity = String(1 - progress * .45 - leaving * .1);
        sheet.style.setProperty('--page-turn', String(progress));
      }
      setChapter(current);
    }
    function schedule() {
      if (!frame) frame = requestAnimationFrame(update);
    }
    update();
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    motion.addEventListener('change', schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      motion.removeEventListener('change', schedule);
      sections.forEach(section => {
        const sheet = section.querySelector<HTMLElement>('.chapter-sheet');
        sheet?.removeAttribute('style');
      });
    };
  }, []);
  return { main, chapter };
}
