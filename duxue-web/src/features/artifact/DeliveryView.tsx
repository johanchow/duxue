import { useEffect, useRef, useState } from 'react';
import { MathStageHost } from '../../renderers/MathStageHost';
import { CoursewareProblemCard } from './components/CoursewareProblemCard';
import { buildProblemCardModel, type ProblemCardModel } from './problemCardModel';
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

type Review = { approved: string[]; reveal: number; stage?: string };
const empty: Review = { approved: [], reveal: 0 };
const keyOf = (item: Target) => item.id + ':' + item.version;
const ready = (review?: Review) =>
  Boolean(review?.approved.length || review?.stage);

export function DeliveryView({
  close,
  queue: items,
  index: currentIndex,
  onNavigate,
  restored,
}: {
  close: () => void;
  queue: Target[];
  index: number;
  onNavigate: (nextIndex: number) => void;
  restored: boolean;
}) {
  const target = items[currentIndex];
  const direct = Boolean(items.length === 1 && target.directPresent);
  const wasFullscreen = useRef(Boolean(document.fullscreenElement));
  const [covered, setCovered] = useState(() => restored && !direct);
  const [reviews, setReviews] = useState<Record<string, Review>>({});
  const [view, setView] = useState<Scope>(() =>
    direct ? { ...prepare, stage: 'preview' } : prepare,
  );
  const [active, setActive] = useState(
    () => !document.hidden && navigator.onLine,
  );
  const [problemModel, setProblemModel] = useState<ProblemCardModel | null>(null);
  const [showProblem, setShowProblem] = useState(false);

  useEffect(() => {
    setProblemModel(null);
    setShowProblem(false);
    if (!direct) return;
    let live = true;
    api(`guardian/courseware/${target.id}${target.version ? `?version=${target.version}` : ''}`)
      .then((d) => {
        if (!live) return;
        setProblemModel(buildProblemCardModel(d));
      })
      .catch(() => {
        // Non-courseware or unavailable source metadata: keep fullscreen stage unaffected.
      });
    return () => {
      live = false;
    };
  }, [direct, target.id, target.version]);
  const key = keyOf(target);
  const review = reviews[key] ?? empty;
  const reviewing = view.mode === 'prepare';
  const presenting = view.mode === 'present';
  const count = items.filter((item) => ready(reviews[keyOf(item)])).length;
  const scope: Scope = reviewing
    ? view
    : {
        mode: view.mode,
        audience: view.audience,
        approved: view.audience === 'student' ? review.approved : [],
        reveal: presenting ? review.reveal : 0,
        stage: presenting ? review.stage : undefined,
      };

  function updateReview(change: (prev: Review) => Review) {
    setReviews((all) => ({ ...all, [key]: change(all[key] ?? empty) }));
  }

  function navigate(index: number) {
    if (reviewing) setView(prepare);
    onNavigate(index);
  }

  function present(index: number) {
    void document.documentElement.requestFullscreen?.().catch(() => {});
    setView({ ...prepare, mode: 'present', audience: 'student' });
    onNavigate(index);
  }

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
  useEffect(() => {
    if (!direct) return;
    const onFsChange = () => {
      if (document.fullscreenElement) {
        wasFullscreen.current = true;
      } else if (wasFullscreen.current) {
        wasFullscreen.current = false;
        close();
      }
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, [direct, close]);
  function leave() {
    if (document.fullscreenElement)
      void document.exitFullscreen().catch(() => {});
    if (direct) {
      close();
      return;
    }
    if (presenting) setCovered(true);
    if (reviewing && !scope.stage) close();
    else setView(prepare);
  }
  const { pick } = useI18n();
  if (covered)
    return (
      <main className="delivery">
        <p>
          {pick(
            '请停止投屏后进入教师复核。刷新页面仅保留顺序和位置。',
            'Stop projecting before review. Reloading keeps the order and position only.',
          )}
        </p>
        <button onClick={() => setCovered(false)}>
          {pick('进入复核', 'Review')}
        </button>
        <button onClick={close}>{pick('关闭', 'Close')}</button>
      </main>
    );
  return (
    <main className={direct ? 'delivery delivery-direct' : 'delivery'}>
      {direct ? (
        <>
          <div className="delivery-float-actions">
            {problemModel && (
              <button
                type="button"
                className="delivery-exit-float"
                aria-expanded={showProblem}
                onClick={() => setShowProblem((on) => !on)}
              >
                {showProblem ? pick('收起原题', 'Hide Problem') : pick('查看原题', 'Original Problem')}
              </button>
            )}
            <button
              type="button"
              className="delivery-exit-float"
              onClick={leave}
            >
              {pick('退出全屏', 'Exit')}
            </button>
          </div>
          {showProblem && problemModel && (
            <div className="delivery-problem-popover" role="region" aria-label={pick('全屏原题对照', 'Fullscreen original problem')}>
              <CoursewareProblemCard
                coursewareId={target.id}
                model={problemModel}
                isDrafting={false}
              />
            </div>
          )}
        </>
      ) : (
        <div className="delivery-topbar delivery-controls">
          <button onClick={leave}>
            {reviewing && !scope.stage
              ? pick('返回编辑', 'Back to editor')
              : pick('返回复核', 'Back to review')}
          </button>
          {items.length > 1 && (reviewing || presenting) && (
            <div
              className="delivery-queue-nav"
              role="navigation"
              aria-label={pick('连讲队列', 'Delivery queue')}
            >
              <button
                type="button"
                disabled={currentIndex <= 0}
                onClick={() => navigate(currentIndex - 1)}
              >
                {pick('上一份', 'Previous')}
              </button>
              <span className="delivery-queue-counter">
                {currentIndex + 1} / {items.length}
              </span>
              <button
                type="button"
                disabled={currentIndex >= items.length - 1}
                onClick={() => navigate(currentIndex + 1)}
              >
                {pick('下一份', 'Next')}
              </button>
            </div>
          )}
        </div>
      )}
      {reviewing && items.length > 1 && (
        <div className="delivery-controls queue-review">
          <strong>
            {pick(
              `已选内容 ${count}/${items.length} 份`,
              `${count}/${items.length} selected`,
            )}
          </strong>
          {items.map((item, i) => (
            <button
              key={keyOf(item)}
              aria-current={currentIndex === i ? 'step' : undefined}
              onClick={() => navigate(i)}
            >
              {i + 1}
              {ready(reviews[keyOf(item)]) ? ' ✓' : ''}
            </button>
          ))}
          <button disabled={!count || !active} onClick={() => present(0)}>
            {pick('从头连讲', 'Present from start')}
          </button>
          {count < items.length && (
            <small>
              {pick(
                '未复核的资源会暂停展示，可跳过。',
                'Unreviewed items are hidden and can be skipped.',
              )}
            </small>
          )}
        </div>
      )}
      {presenting && !ready(review) ? (
        <p role="status">
          {pick('本份内容尚未复核，请跳过。', 'Not reviewed. Skip this item.')}
        </p>
      ) : active ? (
        <Preview
          key={deliveryPath(target, scope)}
          target={target}
          scope={scope}
          direct={direct}
          reviewState={review}
          updateReview={updateReview}
          change={setView}
          present={() => present(currentIndex)}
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
  direct,
  change,
  reviewState,
  updateReview,
  present,
}: {
  target: Target;
  scope: Scope;
  direct?: boolean;
  change: (scope: Scope) => void;
  reviewState: Review;
  updateReview: (fn: (prev: Review) => Review) => void;
  present: () => void;
}) {
  const { pick } = useI18n();
  const [doc, setDoc] = useState<Delivery>();
  const [failed, setFailed] = useState(false);
  const selected = reviewState.approved;
  function select(approved: string[]) {
    updateReview(() => ({ approved, reveal: 0 }));
  }
  const path = deliveryPath(target, scope);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const data = readDelivery(await api(path), target, scope);
        if (!live) return;
        if (direct && scope.mode === 'prepare') {
          if (data.stage?.id) {
            updateReview(() => ({
              approved: [],
              reveal: 0,
              stage: data.stage!.id,
            }));
            change({
              ...prepare,
              mode: 'present',
              audience: 'student',
              stage: data.stage.id,
            });
            return;
          }
          change(prepare);
        }
        if (scope.mode === 'prepare' && !scope.stage) {
          const available = new Set(data.candidates?.map((c) => c.id));
          updateReview((prev) => {
            if (prev.stage) return data.stage_available ? prev : empty;
            const approved = prev.approved.filter((id) => available.has(id));
            return approved.length === prev.approved.length
              ? prev
              : { approved, reveal: 0 };
          });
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
    if (mode === 'present') return present();
    change({
      mode,
      audience,
      approved: audience === 'student' ? selected : [],
      reveal: 0,
    });
  }
  const pureStage = Boolean(direct && !review && doc.stage);
  return (
    <article className={review ? 'delivery-review' : 'delivery-preview'}>
      {!pureStage && (
        <>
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
        </>
      )}
      {doc.stage ? (
        <>
          <MathStageHost
            key={doc.stage.id}
            teaching={doc.stage.teaching}
            htmlStage={doc.stage.html}
            title={doc.title}
            presentation={!review}
          />
          {review && (
            <div className="delivery-controls">
              <p>
                {pick(
                  '请检查所有可操作状态，包括隐藏答案、姓名和批注。批准后将完整展示互动内容，替代静态片段。',
                  'Check every interactive state for answers, names and notes. Approval replaces the static selection.',
                )}
              </p>
              <button
                onClick={() => {
                  updateReview(() => ({
                    approved: [],
                    reveal: 0,
                    stage: doc.stage!.id,
                  }));
                  change(prepare);
                }}
              >
                {pick('批准整份互动演示', 'Approve full interaction')}
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          {review && doc.stage_available && (
            <div className="delivery-controls">
              <button onClick={() => change({ ...prepare, stage: 'preview' })}>
                {pick('复核互动演示', 'Review interaction')}
              </button>
              {reviewState.stage && (
                <>
                  <span>
                    {pick('已批准整份互动演示', 'Interaction approved')}
                  </span>
                  <button onClick={() => select([])}>
                    {pick('改用静态片段', 'Use static content')}
                  </button>
                  <button onClick={present}>
                    {pick('开始授课', 'Present')}
                  </button>
                </>
              )}
            </div>
          )}
          {!blocked &&
            !(review && reviewState.stage) &&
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
                          updateReview((prev) => ({
                            ...prev,
                            reveal: prev.reveal + 1,
                          }))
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
        </>
      )}
    </article>
  );
}
