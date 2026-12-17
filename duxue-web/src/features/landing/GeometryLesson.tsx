import Image from 'next/image';
import { useEffect, useRef, useState } from 'react';
import { lessonExample } from '../../api/lesson-example';
import { useI18n } from '../../i18n';
import { MathStageHost } from '../../renderers/MathStageHost';

function LessonStage() {
  const { pick } = useI18n();
  const [stage, setStage] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    lessonExample(request.signal)
      .then(setStage)
      .catch(() => {
        if (!request.signal.aborted) setFailed(true);
      });
    return () => request.abort();
  }, []);
  if (failed)
    return (
      <p role="alert">
        {pick('课件载入失败，请关闭后重试。', 'Could not load the lesson. Close and retry.')}
      </p>
    );
  if (!stage) return <p role="status">{pick('正在载入课件…', 'Loading lesson…')}</p>;
  return (
    <MathStageHost
      htmlStage={stage}
      presentation
      title={pick('四棱锥互动课件', 'Pyramid lesson')}
      screenshot="/examples/pyramid.webp"
    />
  );
}

export function GeometryLesson() {
  const { pick } = useI18n();
  const modal = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <div className="geometry">
      <button
        className="preview-lesson"
        aria-haspopup="dialog"
        onClick={() => {
          modal.current?.showModal();
          setOpen(true);
        }}
      >
        <Image
          src="/examples/pyramid.webp"
          alt={pick('四棱锥课件第 10 步截图', 'Step 10 of the original lesson')}
          width={1250}
          height={770}
          unoptimized
        />
        <span>{pick('打开原课件', 'Open lesson')} ↗</span>
      </button>
      <dialog
        className="lesson-modal"
        ref={modal}
        onClose={() => setOpen(false)}
        aria-labelledby="lesson-title"
      >
        <div className="panel-title">
          <b id="lesson-title">{pick('高考数学 · 原课件', 'Original lesson · Chinese')}</b>
          <button onClick={() => modal.current?.close()}>{pick('关闭', 'Close')} ×</button>
        </div>
        {open && <LessonStage />}
      </dialog>
    </div>
  );
}
