import { type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { lessonExample, type LessonExample } from '../../api/lesson-example';
import { useI18n } from '../../i18n';
import { MathStageHost } from '../../renderers/MathStageHost';

type LessonProps = { example: LessonExample; title: string };

function LessonStage({ example, title }: LessonProps) {
  const { pick } = useI18n();
  const [stage, setStage] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    lessonExample(example, request.signal)
      .then(setStage)
      .catch(() => {
        if (!request.signal.aborted) setFailed(true);
      });
    return () => request.abort();
  }, [example]);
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
      title={title}
      screenshot={`/examples/${example}.webp`}
    />
  );
}

export function LessonPreview({
  example, title, className, children,
}: LessonProps & { className: string; children: ReactNode }) {
  const { pick } = useI18n();
  const titleId = useId();
  const modal = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className={className}
        aria-haspopup="dialog"
        onClick={() => {
          modal.current?.showModal();
          setOpen(true);
        }}
      >
        {children}
      </button>
      <dialog
        className="lesson-modal"
        ref={modal}
        onClose={() => setOpen(false)}
        aria-labelledby={titleId}
      >
        <div className="panel-title">
          <b id={titleId}>{title}</b>
          <button onClick={() => modal.current?.close()}>{pick('关闭', 'Close')} ×</button>
        </div>
        {open && <LessonStage example={example} title={title} />}
      </dialog>
    </>
  );
}
