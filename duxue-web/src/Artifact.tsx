import { useState, useEffect, useRef } from 'react';
import Markdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { api } from './api';
import { CountDiagram } from './Geometry';
export type Data = Record<string, any>;
export type Resource = {
  artifact_id: string;
  artifact_type: string;
  title?: string;
  source?: string;
};
export function Rich({ text }: { text?: string }) {
  const markdown = (text || '')
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, value) => '\n$$\n' + value + '\n$$\n')
    .replace(/\\\(([\s\S]*?)\\\)/g, (_, value) => '$' + value + '$');
  return (
    <div className="rich">
      <Markdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[[rehypeKatex, { trust: false }]]}
        components={{
          img: ({ alt }) => <span>{alt}</span>,
          a: ({ children }) => <span>{children}</span>,
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}
function Stage({ spec }: { spec: Data }) {
  const [x, setX] = useState(0);
  const p = spec.payload || {},
    points = p.points;
  const svg =
    spec.static_fallback_svg || (spec.kind === 'layered_svg' ? p.svg : '');
  const fallback = (
    <figure>
      {svg && (
        <img
          alt={spec.alt || spec.title}
          src={'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg)}
        />
      )}
      <figcaption>
        {spec.static_fallback_text || spec.alt || spec.title}
      </figcaption>
    </figure>
  );
  if (spec.min_runtime_version && spec.min_runtime_version !== '1.0')
    return fallback;
  if (
    spec.kind === 'component_scene' &&
    !p.degraded &&
    p.component === 'geometry_2d' &&
    Array.isArray(p.elements) &&
    Object.keys(p).every((k) =>
      ['component', 'description', 'elements'].includes(k),
    )
  ) {
    return <CountDiagram elements={p.elements} fallback={fallback} />;
  }
  if (
    spec.kind === 'component_scene' &&
    !p.degraded &&
    p.component === 'solid_geometry_3d' &&
    ['cube', 'pyramid'].includes(p.shape) &&
    Object.keys(p).every((k) => ['component', 'shape'].includes(k))
  ) {
    const cube = p.shape === 'cube';
    const base = [
      [-1, -1, -1],
      [1, -1, -1],
      [1, -1, 1],
      [-1, -1, 1],
    ];
    const vertices = [
      ...base,
      ...(cube ? base.map(([a, , c]) => [a, 1, c]) : [[0, 1, 0]]),
    ];
    const angle = ((x + 28) * Math.PI) / 180;
    const projected = vertices.map(([a, b, c]) => [
      150 + 50 * (a * Math.cos(angle) - c * Math.sin(angle)),
      100 - 50 * b + 18 * (a * Math.sin(angle) + c * Math.cos(angle)),
    ]);
    const edges = base.flatMap((_, i) => [
      [i, (i + 1) % 4],
      [i, cube ? i + 4 : 4],
      ...(cube ? [[i + 4, ((i + 1) % 4) + 4]] : []),
    ]);
    return (
      <figure>
        <svg
          viewBox="0 0 300 200"
          role="img"
          aria-label={spec.alt || spec.title}
        >
          {edges.map(([a, b]) => (
            <line
              key={a + '-' + b}
              x1={projected[a][0]}
              y1={projected[a][1]}
              x2={projected[b][0]}
              y2={projected[b][1]}
              stroke="#337966"
              strokeWidth="2"
            />
          ))}
        </svg>
        <label>
          旋转角度 {x}°
          <input
            type="range"
            min="-180"
            max="180"
            value={x}
            onChange={(e) => setX(+e.target.value)}
          />
        </label>
      </figure>
    );
  }
  if (
    spec.kind !== 'component_scene' ||
    p.degraded ||
    p.component !== 'coord_plane_2d' ||
    !Array.isArray(points) ||
    points.length !== 2 ||
    !Object.keys(p).every((k) =>
      ['component', 'points', 'movable_x'].includes(k),
    ) ||
    !points.every((q) => Number.isFinite(q.x) && Number.isFinite(q.y))
  )
    return fallback;
  const bound =
    Math.max(5, ...points.flatMap((q) => [Math.abs(q.x), Math.abs(q.y)])) *
    1.25;
  const scale = 90 / bound,
    pos = (q: Data) => [150 + q.x * scale, 100 - q.y * scale].join(',');
  return (
    <figure>
      <svg viewBox="0 0 300 200" role="img" aria-label={spec.alt || spec.title}>
        <path d="M0 100h300M150 0v200" stroke="#9baaa5" />
        <polyline
          points={[points[0], ...(p.movable_x ? [{ x, y: 0 }] : []), points[1]]
            .map(pos)
            .join(' ')}
          stroke="#247869"
          strokeWidth="2"
          fill="none"
        />
        {points.map((q, i) => (
          <g key={i}>
            <circle cx={150 + q.x * scale} cy={100 - q.y * scale} r="3" />
            <text x={154 + q.x * scale} y={94 - q.y * scale} fontSize="9">
              {q.id} ({q.x}, {q.y})
            </text>
          </g>
        ))}
      </svg>
      {p.movable_x && (
        <label>
          动点横坐标 {x}
          <input
            type="range"
            min={-bound}
            max={bound}
            step=".1"
            value={x}
            onChange={(e) => setX(+e.target.value)}
          />
        </label>
      )}
    </figure>
  );
}
export function Artifact({
  resource,
  close,
  refresh,
  derive,
}: {
  resource: Resource;
  close: () => void;
  refresh: () => void;
  derive: (prompt: string, course: boolean, material?: File) => void;
}) {
  const cw = resource.artifact_type === 'interactive_courseware',
    path =
      (cw ? 'guardian/courseware/' : 'v1/artifacts/') + resource.artifact_id;
  const [data, setData] = useState<Data>(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [instruction, setInstruction] = useState(''),
    [step, setStep] = useState(0),
    [page, setPage] = useState(1),
    [epoch, setEpoch] = useState(0),
    [presentation, setPresentation] = useState(false);
  const [printAnswers, setPrintAnswers] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let live = true,
      timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const d = await api(path);
        if (!live) return;
        setData(d);
        if (
          cw &&
          ((!d.current_version && !['failed', 'ready'].includes(d.status)) ||
            d.active_revision_pending)
        )
          timer = setTimeout(load, 1800);
      } catch (e) {
        if (live) setError((e as Error).message);
      }
    }
    load();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [path, epoch, cw]);
  useEffect(() => {
    const update = () => setPresentation(!!document.fullscreenElement);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  async function command(action: string) {
    if (!data) return;
    setBusy(true);
    setError('');
    try {
      const common = { command_id: crypto.randomUUID() };
      if (cw)
        await api(
          path + '/' + (action === 'revise' ? 'revisions' : action),
          'POST',
          {
            ...common,
            expected_state_revision: data.state_revision,
            ...(action === 'revise'
              ? {
                  instruction,
                  base_version_no: data.current_version.version_no,
                  target_step_id: data.current_version.steps[step]?.step_id,
                }
              : {}),
          },
        );
      else
        await api(path + '/commands', 'POST', {
          ...common,
          action,
          expected_revision: data.state_revision,
          instruction: action === 'revise' ? instruction : '',
        });
      setInstruction('');
      setEpoch((n) => n + 1);
      refresh();
    } catch (e) {
      setError((e as Error).message);
      setEpoch((n) => n + 1);
    } finally {
      setBusy(false);
    }
  }
  async function libraryChange(remove: boolean) {
    if (!data) return;
    const title = remove ? '' : window.prompt('资源名称', data.title)?.trim();
    if (
      remove ? !window.confirm('确认删除这份已保存的资源及历史版本？') : !title
    )
      return;
    setBusy(true);
    try {
      await api(path, remove ? 'DELETE' : 'PATCH', {
        command_id: crypto.randomUUID(),
        expected_state_revision: data.state_revision,
        title,
      });
      refresh();
      if (remove) close();
      else setEpoch((n) => n + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const source =
    resource.source ||
    (resource.artifact_type === 'grading_report'
      ? '/api/' + path + '/images/'
      : undefined);
  async function continueFrom(block: Data, course: boolean) {
    const prompt = course
      ? block.stem
      : '围绕以下题目出两道变式练习：' + block.stem;
    if (!source || !block.page) {
      derive(prompt, course);
      return;
    }
    setBusy(true);
    try {
      const response = await fetch(source + (block.page - 1), {
        cache: 'no-store',
      });
      if (!response.ok)
        throw new Error('无法读取这道题的原页，请重新打开资源后重试');
      const blob = await response.blob();
      derive(
        prompt,
        course,
        new File(
          [blob],
          '材料第' + block.page + '页.' + (blob.type.split('/')[1] || 'png'),
          { type: blob.type },
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const steps = data?.current_version?.steps || [],
    s = steps[step] || steps[0],
    controls = cw ? data?.history_controls : data;
  return (
    <section
      className={
        'paper ' +
        (presentation ? 'presenting ' : '') +
        (printAnswers ? 'with-answers' : '')
      }
      ref={panel}
    >
      <div className="paperhead">
        {!presentation && (
          <button className="close" aria-label="关闭资源" onClick={close}>
            ×
          </button>
        )}
        <small>
          {cw
            ? '互动课件'
            : resource.artifact_type === 'grading_report'
              ? '批改诊断'
              : '教案与练习'}
        </small>
        <h2>{data?.title || resource.title || '教学资源'}</h2>
      </div>
      {error && (
        <p role="alert">
          {error}{' '}
          <button
            onClick={() => {
              setError('');
              setEpoch((n) => n + 1);
            }}
          >
            重新读取
          </button>
        </p>
      )}
      {!data && !error && <p>正在打开…</p>}
      {data && (
        <>
          <div className="tools">
            {resource.artifact_type === 'lesson_pack' && (
              <label>
                <input
                  type="checkbox"
                  checked={printAnswers}
                  onChange={(e) => setPrintAnswers(e.target.checked)}
                />
                打印参考答案
              </label>
            )}
            <button onClick={() => window.print()}>打印 / PDF</button>
            {cw && (
              <button
                onClick={() => {
                  if (presentation) {
                    setPresentation(false);
                    if (document.fullscreenElement) document.exitFullscreen();
                  } else {
                    setPresentation(true);
                    panel.current?.requestFullscreen?.().catch(() => {});
                  }
                }}
              >
                {presentation ? '退出授课' : '全屏授课'}
              </button>
            )}
          </div>
          {cw ? (
            s ? (
              <>
                <div className="steps">
                  {steps.map((v: Data, i: number) => (
                    <button
                      className={i === step ? 'active' : ''}
                      key={v.step_id}
                      onClick={() => setStep(i)}
                    >
                      {i + 1} · {v.title}
                    </button>
                  ))}
                </div>
                <h3>{s.title}</h3>
                <Rich text={s.action_what} />
                <Rich text={s.thinking_why} />
                {s.visual_spec && (
                  <Stage
                    key={s.step_id + data.state_revision}
                    spec={s.visual_spec}
                  />
                )}
              </>
            ) : (
              <p>
                {data.status === 'failed'
                  ? '课件生成失败，请调整要求再试。'
                  : '正在制作课件…'}
              </p>
            )
          ) : (
            <div className={source ? 'review' : ''}>
              {source && (
                <figure>
                  <img src={source + (page - 1)} alt={'作业原页 ' + page} />
                  <figcaption>第 {page} 页</figcaption>
                </figure>
              )}
              <div>
                {data.blocks?.map((b: Data, i: number) => (
                  <article key={i}>
                    {b.label && (
                      <strong className="printonly">
                        {b.page ? '第 ' + b.page + ' 页 · ' : ''}
                        {b.label}
                      </strong>
                    )}
                    {b.page && (
                      <button onClick={() => setPage(b.page)}>
                        第 {b.page} 页 · {b.label}
                      </button>
                    )}
                    <Rich text={b.stem || b.text} />
                    {b.student_answer && <p>学生作答　{b.student_answer}</p>}
                    {b.status && (
                      <small>
                        {
                          (
                            {
                              verified: '已核验',
                              correct: '正确',
                              incorrect: '需订正',
                              needs_manual_review: '待人工复核',
                            } as Data
                          )[b.status]
                        }
                      </small>
                    )}
                    <Rich text={b.explanation} />
                    {b.reference_answers && (
                      <>
                        <div className="print-answer">
                          <strong>参考答案</strong>
                          <Rich
                            text={Object.values(b.reference_answers).join('；')}
                          />
                        </div>
                        <details className="answers">
                          <summary>参考答案</summary>
                          <Rich
                            text={Object.values(b.reference_answers).join('；')}
                          />
                        </details>
                      </>
                    )}
                    {b.stem && (
                      <div className="tools">
                        <button
                          disabled={busy}
                          onClick={() => continueFrom(b, true)}
                        >
                          制作讲解课件
                        </button>
                        <button
                          disabled={busy}
                          onClick={() => continueFrom(b, false)}
                        >
                          生成巩固题
                        </button>
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </div>
          )}
          {cw && (
            <div className="printonly">
              {steps.map((item: Data) => (
                <article key={item.step_id}>
                  <h3>{item.title}</h3>
                  <Rich text={item.action_what} />
                  <Rich text={item.thinking_why} />
                  {item.visual_spec && <Stage spec={item.visual_spec} />}
                </article>
              ))}
            </div>
          )}
          {!presentation && (!cw || s) && (
            <div className="editing">
              <div className="tools">
                <button
                  disabled={
                    busy || data.saved || data.retention_status === 'saved'
                  }
                  onClick={() => command('save')}
                >
                  {data.saved || data.retention_status === 'saved'
                    ? '已保存'
                    : '保存到资源库'}
                </button>
                {(data.saved || data.retention_status === 'saved') && (
                  <>
                    <button
                      disabled={busy}
                      onClick={() => libraryChange(false)}
                    >
                      重命名
                    </button>
                    <button disabled={busy} onClick={() => libraryChange(true)}>
                      删除资源
                    </button>
                  </>
                )}
                {['undo', 'redo'].map((a, i) => (
                  <button
                    key={a}
                    disabled={busy || !controls?.['can_' + a]}
                    onClick={() => command(a)}
                  >
                    {i ? '重做' : '撤销'}
                  </button>
                ))}
              </div>
              <label>
                {cw ? '修订当前步骤' : '修订教学资源'}
                <textarea
                  value={instruction}
                  onChange={(e) => setInstruction(e.target.value)}
                  placeholder="写明要修改的部分和要求"
                />
              </label>
              <button
                disabled={
                  busy || !instruction.trim() || data.active_revision_pending
                }
                onClick={() => command('revise')}
              >
                提交修订
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
