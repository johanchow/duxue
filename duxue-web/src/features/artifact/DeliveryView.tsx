import { useEffect, useState } from 'react';
import { api } from '../../api';
import {
  deliveryPath,
  readDelivery,
  type Scope,
  type Target,
  type Segment,
  type Delivery,
} from '../../api/delivery';
import { useI18n } from '../../i18n';

const prepare: Scope = {
  mode: 'prepare',
  audience: 'teacher',
  approved: [],
  reveal: 0,
};

function Content({ block }: { block: Segment }) {
  if (block.kind === 'image_asset') return <img alt="" src={block.data_url} />;
  if (block.kind === 'write_space') return <div className="write-space" />;
  return <p>{block.text}</p>;
}

export function DeliveryView({
  close,
  ...target
}: Target & { close: () => void }) {
  const [scope, setScope] = useState(prepare);
  const [active, setActive] = useState(true);
  useEffect(() => {
    const update = () => setActive(!document.hidden && navigator.onLine);
    const hide = () => setActive(false);
    const old = document.title;
    document.title = '学习材料';
    update();
    document.addEventListener('visibilitychange', update);
    window.addEventListener('pagehide', hide);
    window.addEventListener('pageshow', update);
    window.addEventListener('offline', hide);
    window.addEventListener('online', update);
    return () => {
      document.title = old;
      document.removeEventListener('visibilitychange', update);
      window.removeEventListener('pagehide', hide);
      window.removeEventListener('pageshow', update);
      window.removeEventListener('offline', hide);
      window.removeEventListener('online', update);
    };
  }, []);
  function leave() {
    if (document.fullscreenElement)
      void document.exitFullscreen().catch(() => {});
    if (scope.mode === 'prepare') close();
    else setScope(prepare);
  }
  const { pick } = useI18n();
  return (
    <main className="delivery">
      <button className="delivery-controls" onClick={leave}>
        {scope.mode === 'prepare'
          ? pick('返回编辑', 'Back to editor')
          : pick('返回复核', 'Back to review')}
      </button>
      {active ? (
        <Preview
          key={deliveryPath(target, scope)}
          target={target}
          scope={scope}
          change={setScope}
        />
      ) : (
        <p>
          {pick('连接恢复后重新验证权限', 'Access will be checked when online')}
        </p>
      )}
    </main>
  );
}

function Preview({
  target,
  scope,
  change,
}: {
  target: Target;
  scope: Scope;
  change: (scope: Scope) => void;
}) {
  const { pick } = useI18n();
  const [doc, setDoc] = useState<Delivery>();
  const [failed, setFailed] = useState(false);
  const [selected, select] = useState<string[]>([]);
  const path = deliveryPath(target, scope);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const data = readDelivery(await api(path), target, scope);
        if (!live) return;
        if (scope.mode === 'prepare') {
          const available = new Set(data.candidates?.map((c) => c.id));
          select((ids) => ids.filter((id) => available.has(id)));
        }
        setDoc(data);
        timer = setTimeout(refresh, 30000);
      } catch {
        if (live) {
          setDoc(undefined);
          setFailed(true);
        }
      }
    }
    void refresh();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [path]);
  if (failed)
    return (
      <p role="alert">
        {pick(
          '无法验证交付权限或版本，请返回重试',
          'Unable to verify access or version',
        )}
      </p>
    );
  if (!doc) return <p>{pick('正在核对版本…', 'Checking version…')}</p>;
  const review = scope.mode === 'prepare';
  const blocked = doc.delivery_grade === 'blocked';
  function start(mode: Scope['mode'], audience: Scope['audience'] = 'student') {
    if (mode === 'present')
      void document.documentElement.requestFullscreen?.().catch(() => {});
    change({
      mode,
      audience,
      approved: audience === 'student' ? selected : [],
      reveal: 0,
    });
  }
  return (
    <article className={review ? 'delivery-review' : 'delivery-preview'}>
      <small>
        {scope.audience === 'teacher'
          ? pick('教师用 · 请勿分发', 'Teacher only')
          : pick('学生用', 'Student')}{' '}
        · v{target.version}
      </small>
      <h1>{doc.title}</h1>
      {doc.warnings.map((w) => (
        <p role="status" key={w}>
          {w}
        </p>
      ))}
      {!blocked &&
        (review ? (
          <>
            <p>
              {pick(
                '仅勾选可公开的片段。请逐项检查姓名、作答、答案和批注。',
                'Select only public material. Check names, responses, answers and notes.',
              )}
            </p>
            {doc.candidates?.map((item) => (
              <label key={item.id}>
                <input
                  type="checkbox"
                  checked={selected.includes(item.id)}
                  onChange={(e) =>
                    select(
                      e.target.checked
                        ? [...selected, item.id]
                        : selected.filter((id) => id !== item.id),
                    )
                  }
                />
                <Content block={item} />
              </label>
            ))}
            <div className="delivery-controls">
              <button
                disabled={!selected.length}
                onClick={() => start('present')}
              >
                {pick('开始授课', 'Present')}
              </button>
              <button
                disabled={!selected.length}
                onClick={() => start('study')}
              >
                {pick('自学预览', 'Study preview')}
              </button>
              <button
                disabled={!selected.length}
                onClick={() => start('print')}
              >
                {pick('学生打印预览', 'Student print preview')}
              </button>
              <button onClick={() => start('print', 'teacher')}>
                {pick('教师打印预览', 'Teacher print preview')}
              </button>
            </div>
          </>
        ) : (
          <>
            {doc.blocks.map((block, i) => (
              <Content key={i} block={block} />
            ))}
            <div className="delivery-controls">
              {scope.mode === 'present' &&
                doc.allowed_actions.includes('reveal_next') && (
                  <button
                    onClick={() =>
                      change({ ...scope, reveal: scope.reveal + 1 })
                    }
                  >
                    {pick('展示下一步', 'Reveal next')}
                  </button>
                )}
              {scope.mode === 'print' &&
                (['pdf', 'png'] as const).map(
                  (fmt) =>
                    doc.allowed_actions.includes('export_' + fmt) && (
                      <a
                        key={fmt}
                        download
                        href={'/api/' + deliveryPath(target, scope, fmt)}
                      >
                        {pick('下载 ', 'Download ')}
                        {fmt.toUpperCase()}
                      </a>
                    ),
                )}
            </div>
          </>
        ))}
    </article>
  );
}
