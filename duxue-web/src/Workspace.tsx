import TaskIllustration from './TaskIllustration';
import { useEffect, useRef, useState } from 'react';
import { api, turn } from './api';
import { Artifact, Data, Resource, Rich } from './Artifact';
import Family from './Family';
import { APP_DOWNLOAD_URL } from './Landing';
const tasks = [
  {
    title: '综合创作',
    hint: '',
    prompt: '描述教学目标，或上传材料开始创作…',
  },
  {
    title: '备课出题',
    hint: 'edu.lesson_pack',
    prompt: '例如：为初二学生设计勾股定理讲义，附两道巩固题',
  },
  {
    title: '作业批改',
    hint: 'edu.worksheet_grading',
    prompt: '上传作业原页，说明希望重点检查的题目…',
  },
  {
    title: '互动课件',
    hint: 'edu.interactive_courseware',
    prompt: '输入题目，说明希望演示的过程…',
  },
];
const kinds: Data = {
  lesson_pack: '教案与练习',
  grading_report: '批改诊断',
  interactive_courseware: '互动课件',
};
export default function Workspace({ logout, bind }: { bind: () => void; logout: () => Promise<void> }) {
  const [section, sectionSet] = useState('工作台'),
    [threads, setThreads] = useState<Data[]>([]),
    [tid, setTid] = useState(''),
    [messages, setMessages] = useState<Data[]>([]),
    [task, setTask] = useState(0),
    [outputs, setOutputs] = useState<string[]>([]),
    [draft, setDraft] = useState(''),
    [files, setFiles] = useState<File[]>([]),
    [resource, setResource] = useState<Resource>(),
    [library, setLibrary] = useState<Resource[]>([]),
    [filter, setFilter] = useState(''),
    [pending, setPending] = useState<Record<string, string>>({}),
    [creating, setCreating] = useState(false),
    [error, setError] = useState(''),
    [wards, setWards] = useState<Data[]>([]),
    [ward, setWard] = useState(''),
    [summary, setSummary] = useState<Data>();
  const fileInput = useRef<HTMLInputElement>(null),
    generation = useRef(0),
    alive = useRef(true);
  const active = useRef({ id: tid, section });
  active.current = { id: tid, section };
  const attempts = useRef(
    new Map<string, { signature: string; command: string; keys: string[] }>(),
  );
  const drafts = useRef(
    new Map<
      string,
      { text: string; files: File[]; task: number; outputs: string[] }
    >(),
  );
  const busy = creating || !!pending[tid],
    progress = pending[tid] || '准备材料';
  const fail = (e: unknown) => setError((e as Error).message);
  async function list(path: string) {
    let cursor = '',
      items: Data[] = [];
    do {
      const p = await api(
        path + (cursor ? '?cursor=' + encodeURIComponent(cursor) : ''),
      );
      items.push(...p.items);
      cursor = p.next_cursor;
    } while (cursor);
    return items;
  }
  async function refresh() {
    setLibrary((await list('v1/artifacts')) as Resource[]);
  }
  async function open(id: string) {
    const n = ++generation.current;
    if (tid) drafts.current.set(tid, { text: draft, files, task, outputs });
    const saved = id ? drafts.current.get(id) : undefined;
    setTid(id);
    setResource(undefined);
    setMessages([]);
    setDraft(saved?.text || '');
    setFiles(saved?.files || []);
    setTask(saved?.task || 0);
    setOutputs(saved?.outputs || []);
    setWard('');
    setError('');
    sectionSet('工作台');
    if (id) {
      const m = await api('v1/conversations/' + id + '/messages');
      if (n === generation.current) {
        setMessages(m.items);
        setWard(m.context_ward_id || '');
      }
    }
  }
  useEffect(() => {
    alive.current = true;
    list('v1/conversations')
      .then(async (t) => {
        if (alive.current) {
          setThreads(t);
          if (!generation.current && t.length) await open(t[0].thread_id);
        }
      })
      .catch(fail);
    refresh().catch(fail);
    api('wards').then(setWards).catch(fail);
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    let live = true;
    setSummary(undefined);
    if (ward && tid)
      api('v1/conversations/' + tid + '/ward-summary')
        .then((s) => {
          if (live && s.ward_id === ward) setSummary(s);
        })
        .catch((e) => {
          if (live) fail(e);
        });
    return () => {
      live = false;
    };
  }, [ward, tid]);
  function add(input: File[]) {
    if (
      input.some(
        (f) =>
          !['image/jpeg', 'image/png', 'image/webp'].includes(f.type) ||
          f.size > 10 * 1024 * 1024,
      ) ||
      files.length + input.length > 4
    ) {
      setError('每次最多 4 张 JPG、PNG 或 WebP 图片，每张不超过 10 MB。');
      return;
    }
    setFiles([...files, ...input]);
    setError('');
  }
  async function course(message: Data, keys: string[], prompt: string) {
    const d = await api('guardian/courseware', 'POST', {
      command_id: 'turn-' + message.message_id,
      prompt_text: prompt.slice(0, 2400),
      attachment_keys: keys,
    });
    if (
      active.current.id !== message.thread_id ||
      active.current.section !== '工作台'
    )
      return;
    setResource({
      artifact_type: 'interactive_courseware',
      artifact_id: d.courseware_id,
      title: '互动课件',
    });
    setMessages((m) =>
      m.map((item) =>
        item.role === 'assistant' && item.message_id === message.message_id
          ? { ...item, courseware_id: d.courseware_id }
          : item,
      ),
    );
  }
  async function send() {
    if (busy || (!draft.trim() && !files.length)) return;
    setError('');
    let id = tid;
    const status = (value: string) =>
      setPending((old) => ({ ...old, [id]: value }));
    const visible = () =>
      active.current.id === id && active.current.section === '工作台';
    try {
      if (!id) setCreating(true);
      if (!id) {
        const t = await api('v1/conversations', 'POST', {
          title: '新对话',
          context_ward_id: ward || null,
        });
        id = t.thread_id;
        active.current.id = id;
        setTid(id);
        setThreads((old) => [t, ...old]);
      }
      setCreating(false);
      status('准备材料');
      const signature = JSON.stringify([
        id,
        draft,
        task,
        outputs,
        files.map((f) => [f.name, f.size, f.lastModified]),
      ]);
      let pending = attempts.current.get(id);
      if (!pending || pending.signature !== signature) {
        pending = { signature, command: crypto.randomUUID(), keys: [] };
        attempts.current.set(id, pending);
      }
      for (const f of files.slice(pending.keys.length)) {
        if (!alive.current) return;
        pending.keys.push((await api('materials', 'POST', f)).key);
      }
      if (!alive.current) return;
      const keys = pending.keys,
        content = draft.trim() || tasks[task].title;
      status('已提交，正在处理');
      const answer = await turn(
        {
          thread_id: id,
          command_id: pending.command,
          mode: 'guardian_explain',
          content,
          attachment_keys: keys,
          ...(task
            ? { skill_hint: tasks[task].hint }
            : { requested_artifacts: outputs }),
        },
        status,
      );
      if (!alive.current) return;
      const history = await api('v1/conversations/' + id + '/messages');
      if (visible()) setMessages(history.items);
      setThreads((ts) =>
        ts.map((t) =>
          t.thread_id === id ? { ...t, title: history.title } : t,
        ),
      );
      if (visible()) {
        setDraft('');
        setFiles([]);
      }
      attempts.current.delete(id);
      drafts.current.delete(id);
      if (!alive.current) return;
      if (task === 3 || answer.recommend_courseware)
        await course(
          { ...answer, thread_id: id },
          keys,
          answer.courseware_prompt || content,
        );
      else if (visible() && answer.artifact_id)
        setResource({
          ...answer,
          source: keys.length
            ? '/api/v1/conversations/' +
              id +
              '/messages/' +
              answer.message_id +
              '/images/'
            : undefined,
        });
    } catch (e) {
      if (visible() || !id) fail(e);
    } finally {
      setCreating(false);
      setPending((old) => {
        const next = { ...old };
        delete next[id];
        return next;
      });
    }
  }
  function nav(s: string) {
    sectionSet(s);
    setResource(undefined);
    setError('');
    if (s === '资源库') refresh().catch(fail);
  }
  return (
    <div className="shell">
      <aside className="nav">
        <div className="brand">
          <b>读</b> 读学
        </div>
        <small>教师与家长工作台</small>
        {['工作台', '资源库', '孩子与家庭'].map((s, i) => (
          <button
            className={section === s ? 'active' : ''}
            key={s}
            onClick={() => nav(s)}
            disabled={creating}
          >
            <span>{['✎', '▤', '⌂'][i]}</span>
            {s}
          </button>
        ))}
        <div className="history">
          <small>最近对话</small>
          {threads.map((t) => (
            <button
              disabled={creating}
              key={t.thread_id}
              className={tid === t.thread_id ? 'selected' : ''}
              onClick={() => open(t.thread_id).catch(fail)}
            >
              {t.title}
              {pending[t.thread_id] ? ' · 生成中' : ''}
            </button>
          ))}
        </div>
        <a
          className="nav-app-link"
          href={APP_DOWNLOAD_URL}
          target="_blank"
          rel="noopener noreferrer"
        >
          下载读学 App ↗
        </a>
        <button onClick={bind}>绑定登录方式</button>
        <button onClick={() => logout().catch(fail)}>退出登录</button>
      </aside>
      <main className={resource ? 'desk split' : 'desk'}>
        <header>
          <span>读学 / {section}</span>
          {section === '工作台' && (
            <button disabled={creating} onClick={() => open('').catch(fail)}>
              ＋ 新建对话
            </button>
          )}
        </header>
        {error && <p role="alert">{error}</p>}
        <div className="workbody">
          {section === '孩子与家庭' ? (
            <Family changed={() => api('wards').then(setWards)} />
          ) : section === '资源库' ? (
            <>
              <h1>我的资源库</h1>
              <div className="tools">
                {['', ...Object.keys(kinds)].map((k) => (
                  <button
                    className={filter === k ? 'active' : ''}
                    key={k}
                    onClick={() => setFilter(k)}
                  >
                    {kinds[k] || '全部资源'}
                  </button>
                ))}
              </div>
              <div className="cards">
                {library
                  .filter((r) => !filter || r.artifact_type === filter)
                  .map((r) => (
                    <button key={r.artifact_id} onClick={() => setResource(r)}>
                      <small>{kinds[r.artifact_type]}</small>
                      <h3>{r.title}</h3>
                    </button>
                  ))}
              </div>
              {!library.some((r) => !filter || r.artifact_type === filter) && (
                <p>此处显示主动保存的教学资源。</p>
              )}
            </>
          ) : (
            <>
              <h1>{messages.length ? '工作对话' : '今天准备教什么？'}</h1>
              <div className="cards">
                {tasks.map((t, i) => (
                  <button
                    disabled={busy}
                    key={t.title}
                    className={task === i ? 'chosen' : ''}
                    onClick={() => setTask(i)}
                  >
                    <TaskIllustration task={i} />
                    <strong>{t.title}</strong>
                  </button>
                ))}
              </div>
              {task === 0 && (
                <fieldset className="deliverables">
                  <legend>交付物（可多选，留空由读学判断）</legend>
                  {Object.entries(kinds).map(([key, label]) => (
                    <label key={key}>
                      <input
                        type="checkbox"
                        checked={outputs.includes(key)}
                        disabled={busy}
                        onChange={(e) =>
                          setOutputs((old) =>
                            e.target.checked
                              ? [...old, key]
                              : old.filter((o) => o !== key),
                          )
                        }
                      />
                      {String(label)}
                    </label>
                  ))}
                </fieldset>
              )}
              {summary && (
                <details className="context">
                  <summary>查看已关联学生的只读学情</summary>
                  {summary.recent_learning_events.length ? (
                    summary.recent_learning_events.map(
                      (event: Data, i: number) => (
                        <p key={i}>
                          {event.summary || '学习记录'} ·{' '}
                          {new Date(event.occurred_at).toLocaleDateString()}
                        </p>
                      ),
                    )
                  ) : (
                    <p>暂无可见学习记录。</p>
                  )}
                </details>
              )}
              <div className="conversation">
                {messages.map((m, i) => {
                  const prev = messages[i - 1],
                    source = prev?.attachment_keys?.length
                      ? '/api/v1/conversations/' +
                        tid +
                        '/messages/' +
                        prev.message_id +
                        '/images/'
                      : undefined;
                  return (
                    <article className={m.role} key={i}>
                      <small>{m.role === 'user' ? '你' : '读学'}</small>
                      <Rich text={m.content} />
                      {m.role === 'user' &&
                        m.attachment_keys?.map((_: string, j: number) => (
                          <img
                            className="thumb"
                            key={j}
                            src={
                              '/api/v1/conversations/' +
                              tid +
                              '/messages/' +
                              m.message_id +
                              '/images/' +
                              j
                            }
                            alt={'材料第 ' + (j + 1) + ' 页'}
                          />
                        ))}
                      {(m.artifacts || (m.artifact_id ? [m] : [])).map(
                        (r: Resource) => (
                          <button
                            key={r.artifact_id}
                            onClick={() => setResource({ ...r, source })}
                          >
                            {r.title || kinds[r.artifact_type]} ↗
                          </button>
                        ),
                      )}
                      {m.courseware_id ? (
                        <button
                          onClick={() =>
                            setResource({
                              artifact_id: m.courseware_id,
                              artifact_type: 'interactive_courseware',
                            })
                          }
                        >
                          打开课件 ↗
                        </button>
                      ) : (
                        m.recommend_courseware && (
                          <button
                            onClick={() =>
                              course(
                                { ...m, thread_id: tid },
                                prev?.attachment_keys || [],
                                m.courseware_prompt || prev?.content || '',
                              ).catch(fail)
                            }
                          >
                            制作讲解课件
                          </button>
                        )
                      )}
                    </article>
                  );
                })}
              </div>
              <div
                className="composer"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (!busy) add(Array.from(e.dataTransfer.files));
                }}
              >
                <textarea
                  aria-label="教学任务"
                  maxLength={2400}
                  value={draft}
                  disabled={busy}
                  onPaste={(e) => {
                    if (e.clipboardData.files.length) {
                      e.preventDefault();
                      add(Array.from(e.clipboardData.files));
                    }
                  }}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder={tasks[task].prompt}
                />
                {files.map((f, i) => (
                  <div key={i} className="row">
                    <small>
                      第 {i + 1} 页 · {f.name}
                    </small>
                    <button
                      disabled={!i || busy}
                      onClick={() => {
                        const copy = [...files];
                        [copy[i], copy[i - 1]] = [copy[i - 1], copy[i]];
                        setFiles(copy);
                      }}
                    >
                      上移
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => setFiles(files.filter((_, j) => j !== i))}
                    >
                      移除
                    </button>
                  </div>
                ))}
                <div className="tools">
                  <input
                    hidden
                    type="file"
                    multiple
                    accept="image/jpeg,image/png,image/webp"
                    ref={fileInput}
                    onChange={(e) => {
                      add(Array.from(e.target.files || []));
                      e.target.value = '';
                    }}
                  />
                  <button
                    disabled={busy}
                    onClick={() => fileInput.current?.click()}
                  >
                    ＋ 添加材料
                  </button>
                  {wards.length > 0 && (
                    <select
                      aria-label="关联学生上下文"
                      disabled={busy}
                      value={ward}
                      onChange={async (e) => {
                        const value = e.target.value;
                        try {
                          if (tid)
                            await api(
                              'v1/conversations/' + tid,
                              'PATCH',
                              value
                                ? { context_ward_id: value }
                                : { clear_context_ward: true },
                            );
                          setWard(value);
                        } catch (err) {
                          fail(err);
                        }
                      }}
                    >
                      <option value="">不关联学生</option>
                      {wards.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.display_name}
                        </option>
                      ))}
                    </select>
                  )}
                  <button
                    className="primary send"
                    disabled={
                      busy ||
                      (!draft.trim() && !files.length) ||
                      ((task === 2 ||
                        (task === 0 && outputs.includes('grading_report'))) &&
                        !files.length)
                    }
                    onClick={send}
                  >
                    {busy ? progress : '开始生成 ↗'}
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
        {resource && (
          <Artifact
            key={resource.artifact_id}
            resource={resource}
            close={() => setResource(undefined)}
            refresh={() => refresh().catch(fail)}
            derive={(prompt, course, material) => {
              if (section === '资源库') open('').catch(fail);
              else nav('工作台');
              setFiles(material ? [material] : []);
              setTask(course ? 3 : 1);
              setDraft(prompt);
            }}
          />
        )}
      </main>
    </div>
  );
}
