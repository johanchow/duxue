import { useEffect, useRef, useState, type RefObject } from 'react';
import { controlStage, type Step, type TeachingPlan } from '../api/mathstage';
import { useI18n } from '../i18n';

export function StageNarration({ plan, frame, stop, disabled }: {
  plan: TeachingPlan;
  frame: RefObject<HTMLIFrameElement | null>;
  stop: { current: ((asking?: boolean) => void) | null };
  disabled: boolean;
}) {
  const { pick } = useI18n();
  const generation = useRef(0);
  const speaking = useRef(false);
  const running = useRef(false);
  const [playing, setPlaying] = useState(false);
  const [bookmark, setBookmark] = useState<Step>();
  const [next, setNext] = useState<Step>();
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState(false);

  function pause(asking = false) {
    generation.current++;
    if (speaking.current) window.speechSynthesis.cancel();
    speaking.current = false;
    if ((asking || running.current) && frame.current?.contentWindow)
      void controlStage(frame.current.contentWindow, { op: 'pause' });
    running.current = false;
    setPlaying(false);
  }

  useEffect(() => {
    stop.current = pause;
    const interrupt = () => pause();
    window.addEventListener('blur', interrupt);
    document.addEventListener('visibilitychange', interrupt);
    return () => {
      stop.current = null;
      window.removeEventListener('blur', interrupt);
      document.removeEventListener('visibilitychange', interrupt);
      pause();
    };
  }, [frame, stop]);
  useEffect(() => { if (disabled) pause(); }, [disabled]);

  async function play(target?: Step) {
    pause();
    const win = frame.current?.contentWindow;
    if (!win || disabled || document.hidden) return;
    const token = generation.current;
    running.current = true;
    setPlaying(true);
    setError(false);
    setNext(undefined);
    function fail() {
      if (generation.current === token) { pause(); setError(true); }
    }
    try {
      const intro = !Object.keys(plan.questions).length;
      let pos = target;
      if (!intro && !pos) {
        const current = await controlStage(win, { op: 'pause' });
        if (generation.current !== token) return;
        if (typeof current !== 'object') return fail();
        pos = current;
      }
      const steps = pos && Object.hasOwn(plan.questions, pos.subquestionId)
        ? plan.questions[pos.subquestionId] : undefined;
      const step = pos && steps?.[pos.currentStep];
      if (!intro && !step) return fail();
      const applied = await controlStage(win, pos ? { op: 'gotoStep', ...pos }
        : plan.guides?.length ? { op: 'guide' } : { op: 'intro', caption: plan.intro });
      if (generation.current !== token) return;
      const text = typeof applied === 'number' ? plan.guides?.[applied] : step?.text ?? plan.intro;
      if (applied === undefined || !text) return fail();
      setBookmark(pos);
      const voice = new SpeechSynthesisUtterance(text);
      voice.lang = 'zh-CN';
      voice.rate = slow ? 0.78 : 1;
      voice.onerror = fail;
      voice.onend = () => {
        if (generation.current !== token) return;
        generation.current++;
        speaking.current = running.current = false;
        setPlaying(false);
        if (pos && steps?.[pos.currentStep + 1]) {
          const following = { ...pos, currentStep: pos.currentStep + 1 };
          if (step?.wait) setNext(following);
          else void play(following);
        }
      };
      speaking.current = true;
      window.speechSynthesis.speak(voice);
    } catch { fail(); }
  }

  if (typeof window === 'undefined' || !window.speechSynthesis || disabled) return null;
  return <div className="delivery-controls">
    <button type="button" onClick={() => playing ? pause() : void play()}>
      {playing ? pick('暂停', 'Pause') : bookmark ? pick('讲当前步', 'Explain this step') :
        plan.intro && !plan.guides?.length ? pick('朗读开场', 'Read introduction') : pick('AI 给我讲', 'Explain aloud')}
    </button>
    {!playing && next && <button type="button" onClick={() => void play(next)}>{pick('继续下一步', 'Continue')}</button>}
    {!playing && bookmark && <button type="button" onClick={() => void play(bookmark)}>{pick('回原步重讲', 'Replay saved step')}</button>}
    <button type="button" disabled={playing} aria-pressed={slow} onClick={() => setSlow(!slow)}>
      {slow ? pick('恢复原速', 'Normal speed') : pick('慢一点', 'Slow down')}
    </button>
    {error && <span role="status">{pick('当前画面暂时无法朗读，请手动操作。', 'Narration unavailable for this view.')}</span>}
  </div>;
}
