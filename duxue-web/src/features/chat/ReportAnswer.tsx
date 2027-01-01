import { useState } from 'react';
import { reportAnswer } from '../../api/answer-review';
import { useI18n } from '../../i18n';

export function ReportAnswer({thread, message, reported}: {
  thread: string; message: string; reported: boolean;
}) {
  const { pick } = useI18n();
  const [status, setStatus] = useState<'idle' | 'sending' | 'done' | 'failed'>('idle');
  const done = reported || status === 'done';
  return (
    <button type="button" className="message-copy-btn" disabled={done || status === 'sending'}
      title={pick('将这条回复标为有误，提交复核', 'Flag this response for review')}
      onClick={async () => {
        setStatus('sending');
        try {
          await reportAnswer(thread, message);
          setStatus('done');
        } catch {
          setStatus('failed');
        }
      }}>
      {done ? pick('已标错', 'Reported') : status === 'failed' ? pick('重试标错', 'Retry report')
        : status === 'sending' ? pick('提交中…', 'Reporting…') : pick('标错', 'Report error')}
    </button>
  );
}
