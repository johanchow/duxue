import { useEffect, useRef, useState } from 'react';
import { api, turn } from './api';
import { Artifact, Data, Resource, Rich } from './Artifact';
import { ProgressBanner } from './ProgressBanner';
import Family from './Family';
import { APP_DOWNLOAD_URL } from './Landing';
const starters = [
  {
    title: '批改作业并诊断错因',
    tag: '批改诊断',
    desc: '上传作业照片，逐题核验手写步骤与错因',
    prompt: '帮我批改这些作业，标出错题原因和需要人工复核的地方。',
  },
  {
    title: '备一节勾股定理讲义',
    tag: '教案与练习',
    desc: '生成微专题教案，并附带自验巩固变式题',
    prompt: '为初二学生备一节 15 分钟的勾股定理复习讲义，附 2 道巩固变式题。',
  },
  {
    title: '把难题做成互动课件',
    tag: '互动课件',
    desc: '分步演示数理过程，支持全屏投屏与局部修订',
    prompt: '把直角三角形勾股定理做成可拖拽边长的动态互动课件，方便课堂讲解。',
  },
  {
    title: '创作「二十四节气」记忆儿歌',
    tag: '自由创作',
    desc: '画原理图、写歌、做闪卡或小实验，直接描述即可',
    prompt: '帮我给小学三年级创作一首《二十四节气》韵律记忆儿歌，带拍手节奏和记忆要点。',
  },
];
const kinds: Data = {
  lesson_pack: '教案与练习',
  grading_report: '批改诊断',
  interactive_courseware: '互动课件',
  creative_work: '图解与创作',
};
export default function Workspace({ logout, bind }: { bind: () => void; logout: () => Promise<void> }) {
  const [section, sectionSet] = useState('工作台'),
    [threads, setThreads] = useState<Data[]>([]),
    [tid, setTid] = useState(''),
    [messages, setMessages] = useState<Data[]>([]),
    [draft, setDraft] = useState(''),
    [files, setFiles] = useState<File[]>([]),
    [resource, setResource] = useState<Resource>(),
    [library, setLibrary] = useState<Resource[]>([]),
    [filter, setFilter] = useState(''),
    [pending, setPending] = useState<Record<string, string>>({}),
    [pendingLogs, setPendingLogs] = useState<Record<string, string[]>>({}),
    [creating, setCreating] = useState(false),
    [error, setError] = useState('');
  const fileInput = useRef<HTMLInputElement>(null),
    promptInput = useRef<HTMLTextAreaElement>(null),
    generation = useRef(0),
    alive = useRef(true);
  const active = useRef({ id: tid, section });
  active.current = { id: tid, section };
  const attempts = useRef(
    new Map<string, { signature: string; command: string; keys: string[] }>(),
  );
  const drafts = useRef(new Map<string, { text: string; files: File[] }>());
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
    if (tid) drafts.current.set(tid, { text: draft, files });
    const saved = id ? drafts.current.get(id) : undefined;
    setTid(id);
    setResource(undefined);
    setMessages([]);
    setDraft(saved?.text || '');
    setFiles(saved?.files || []);
    setError('');
    sectionSet('工作台');
    if (id) {
      const m = await api('v1/conversations/' + id + '/messages');
      if (n === generation.current) {
        setMessages(m.items);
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
    return () => {
      alive.current = false;
    };
  }, []);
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
    const traceHeaders: Record<string, string> = {};
    if (typeof message._traceparent === 'string' && message._traceparent)
      traceHeaders.traceparent = message._traceparent;
    if (typeof message.thread_id === 'string' && message.thread_id)
      traceHeaders['X-Duxue-Thread-Id'] = message.thread_id;
    const d = await api(
      'guardian/courseware',
      'POST',
      {
        command_id: 'turn-' + message.message_id,
        prompt_text: prompt.slice(0, 2400),
        attachment_keys: keys,
      },
      traceHeaders,
    );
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
    const status = (value: string) => {
      setPending((old) => ({ ...old, [id]: value }));
      if (!value) {
        setPendingLogs((old) => {
          const next = { ...old };
          delete next[id];
          return next;
        });
      } else {
        setPendingLogs((old) => {
          const list = old[id] || [];
          if (list[list.length - 1] === value) return old;
          return { ...old, [id]: [...list, value] };
        });
      }
    };
    const visible = () =>
      active.current.id === id && active.current.section === '工作台';
    try {
      if (!id) setCreating(true);
      if (!id) {
        const t = await api('v1/conversations', 'POST', {
          title: '新对话',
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
        content = draft.trim() || '请处理上传的教学材料';
      status('已提交，正在处理');
      const answer = await turn(
        {
          thread_id: id,
          command_id: pending.command,
          mode: 'guardian_explain',
          content,
          attachment_keys: keys,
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
      if (answer.courseware_id && visible())
        setResource({
          artifact_type: 'interactive_courseware',
          artifact_id: answer.courseware_id,
          title: '互动课件',
        });
      else if (answer.recommend_courseware)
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
    ++generation.current;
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
            <Family changed={async () => {}} />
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
                    <button key={r.artifact_id} data-artifact-id={r.artifact_id} onClick={() => setResource(r)}>
                      <small>{kinds[r.artifact_type] || '教学资源'}</small>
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
              {messages.length === 0 ? (
                <div className="work-hero">
                  <h1>今天准备教什么？</h1>
                  <p>直接描述教学需求或上传材料，读学自动规划并生成对应教学资源。</p>
                </div>
              ) : (
                <h1>工作对话</h1>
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
              {busy && (
                <ProgressBanner
                  current={progress}
                  recent={pendingLogs[tid] || []}
                />
              )}
              <div
                className="composer"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (!busy) add(Array.from(e.dataTransfer.files));
                }}
              >
                <textarea
                  ref={promptInput}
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
                  placeholder="说说你想做什么——批改作业、备课出题、做动态课件、画原理图或写记忆儿歌…"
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
                    ＋ 上传材料
                  </button>
                  <button
                    className="primary send"
                    disabled={busy || (!draft.trim() && !files.length)}
                    onClick={send}
                  >
                    {busy ? progress : '开始生成 ↗'}
                  </button>
                </div>
              </div>
              {messages.length === 0 && (
                <div className="starters" aria-label="快捷示例">
                  {starters.map((s) => (
                    <button
                      type="button"
                      className="starter"
                      key={s.title}
                      disabled={busy}
                      onClick={() => {
                        setDraft(s.prompt);
                        promptInput.current?.focus();
                      }}
                    >
                      <div className="starter-head">
                        <strong>{s.title}</strong>
                        <span className="starter-tag">{s.tag}</span>
                      </div>
                      <small>{s.desc}</small>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
        {resource && (
          <Artifact
            key={resource.artifact_id}
            resource={resource}
            threadId={section === '工作台' || resource.artifact_type === 'interactive_courseware' ? tid || undefined : undefined}
            revisionReply={() => {
              const n = generation.current;
              api('v1/conversations/' + tid + '/messages').then((page) => {
                if (alive.current && generation.current === n && active.current.id === tid)
                  setMessages(page.items);
              }).catch(fail);
            }}
            close={() => setResource(undefined)}
            refresh={() => refresh().catch(fail)}
            derive={(prompt, _course, material) => {
              if (section === '资源库') open('').catch(fail);
              else nav('工作台');
              setFiles(material ? [material] : []);
              setDraft(prompt);
              promptInput.current?.focus();
            }}
            retryCourseware={async (prompt) => {
              let id = tid;
              if (section !== '工作台') nav('工作台');
              if (!id) {
                const t = await api('v1/conversations', 'POST', {
                  title: '新对话',
                });
                id = t.thread_id;
                active.current.id = id;
                setTid(id);
                setThreads((old) => [t, ...old]);
              }
              const answer = await turn(
                {
                  thread_id: id,
                  command_id: crypto.randomUUID(),
                  mode: 'guardian_explain',
                  content: prompt.slice(0, 2400),
                  attachment_keys: [],
                  requested_artifacts: ['interactive_courseware'],
                },
                () => {},
              );
              if (!alive.current) return;
              const history = await api('v1/conversations/' + id + '/messages');
              if (active.current.id === id && active.current.section === '工作台') {
                setMessages(history.items);
              }
              setThreads((ts) =>
                ts.map((t) =>
                  t.thread_id === id ? { ...t, title: history.title } : t,
                ),
              );
              if (
                answer.courseware_id &&
                active.current.id === id &&
                active.current.section === '工作台'
              ) {
                setResource({
                  artifact_type: 'interactive_courseware',
                  artifact_id: answer.courseware_id,
                  title: '互动课件',
                });
              } else if (answer.recommend_courseware) {
                await course(
                  { ...answer, thread_id: id },
                  [],
                  answer.courseware_prompt || prompt,
                );
              }
            }}
          />
        )}
      </main>
    </div>
  );
}
