import { useEffect, useRef, useState } from 'react';
import { api, turn } from './api';
import { Artifact, COURSEWARE_FAILURE_MESSAGES, Data, Resource, Rich } from './Artifact';
import { ProgressBanner } from './ProgressBanner';
import Family from './Family';
import { APP_DOWNLOAD_URL } from './Landing';
import { FileThumbnail, ImagePreview } from './MaterialPreview';
import { artifactReferences, deliveryLabels, verificationLabels } from './workbench';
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
const navigationIcons = [
  'M4 5h16v11H9l-5 4V5Z M8 9h8 M8 12h5',
  'M5 4h14v16H5z M8 8h8 M8 12h8 M8 16h5',
  'M3 10l9-7 9 7 M5 9v11h14V9 M10 20v-6h4v6',
];
const artifactIcons: Record<string, string> = {
  grading_report: 'M6 3h12v18H6z M9 8h6 M9 14l2 2 4-4',
  lesson_pack: 'M4 5h7l1 2 1-2h7v13h-7l-1 2-1-2H4z M12 7v11',
  interactive_courseware: 'M3 5h18v12H3z M8 21h8 M12 17v4 M10 8l5 3-5 3z',
  creative_work: 'M4 4h16v16H4z M6 17l5-6 3 4 2-2 2 4 M16 8h.01',
};
function WorkbenchIcon({ path }: { path: string }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18"
    fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
    <path d={path} />
  </svg>;
}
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
    [error, setError] = useState(''),
    [editing, setEditing] = useState(true),
    [artifactEpoch, setArtifactEpoch] = useState(0),
    [wideArtifact, setWideArtifact] = useState(false),
    [mobilePaper, setMobilePaper] = useState(false),
    [artifactData, setArtifactData] = useState<Data>(),
    [outgoing, setOutgoing] = useState<Record<string, { text: string; files: File[] }>>({});
  const target = artifactData?.id === resource?.artifact_id && artifactData?.requested === resource?.version
    ? artifactData : undefined;
  const revisionTarget = editing && target?.editable ? target : undefined;
  const awaitingArtifact = editing && !!resource && !target;
  const conversation = useRef<HTMLDivElement>(null);
  const scrollThread = useRef(tid);
  const inFlight = useRef(new Set<string>());
  function showResource(next?: Resource) {
    setResource(next);
    if (next?.artifact_id !== resource?.artifact_id || next?.version !== resource?.version)
      setArtifactData(undefined);
    setEditing(true);
    setWideArtifact(false);
    setMobilePaper(!!next);
  }
  useEffect(() => {
    const node = conversation.current;
    const smooth = scrollThread.current === tid && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    scrollThread.current = tid;
    if (node) node.scrollTo({ top: node.scrollHeight, behavior: smooth ? 'smooth' : 'instant' });
  }, [messages.length, outgoing, tid]);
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
    showResource();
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
    showResource({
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
  const refreshingDelivery = messages.some((item) => artifactReferences(item).some(
    (ref) => ref.delivery_status === 'drafting' || ref.delivery_status === 'revising',
  ));
  useEffect(() => {
    if (!tid || !refreshingDelivery || section !== '工作台') return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refreshDelivery() {
      try {
        const page = await api('v1/conversations/' + tid + '/messages');
        if (live && active.current.id === tid && !inFlight.current.has(tid)) setMessages(page.items);
      } catch {
        // A dropped poll can be retried without affecting the conversation.
      }
      if (live) timer = setTimeout(refreshDelivery, 1800);
    }
    timer = setTimeout(refreshDelivery, 1800);
    return () => { live = false; clearTimeout(timer); };
  }, [tid, section, refreshingDelivery]);

  async function send(derived?: { prompt: string; files: File[]; kind: string }) {
    const text = derived?.prompt ?? draft;
    const materials = derived?.files ?? files;
    const revision = derived ? undefined : revisionTarget;
    if (busy || inFlight.current.has(tid) || (!text.trim() && !materials.length)) return;
    if (revision?.courseware && text.trim().length > 1200) {
      setError('课件修订要求最多 1200 字。');
      return;
    }
    if (!derived && (awaitingArtifact || (editing && resource && !revision))) return;
    if (revision && (materials.length || !text.trim())) return;
    const initialId = tid;
    inFlight.current.add(initialId);
    const content = text.trim() || '请处理上传的教学材料';
    setOutgoing((old) => ({ ...old, [initialId]: { text: content, files: materials } }));
    setError('');
    let id = tid;
    const status = (value: string) => {
      setPending((old) => {
        const next = { ...old };
        if (value) next[id] = value;
        else delete next[id];
        return next;
      });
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
        inFlight.current.add(id);
        setOutgoing((old) => ({ ...old, [id]: old[initialId] }));
        setThreads((old) => [t, ...old]);
      }
      setCreating(false);
      status('准备材料');
      const signature = JSON.stringify([
        id, text, derived?.kind, revision?.id, revision?.stateRevision,
        materials.map((f) => [f.name, f.size, f.lastModified]),
      ]);
      let pending = attempts.current.get(id);
      if (!pending || pending.signature !== signature) {
        pending = { signature, command: crypto.randomUUID(), keys: [] };
        attempts.current.set(id, pending);
      }
      for (const f of materials.slice(pending.keys.length)) {
        if (!alive.current) return;
        pending.keys.push((await api('materials', 'POST', f)).key);
      }
      if (!alive.current) return;
      const keys = pending.keys;
      status(revision ? '正在提交修订' : '已提交，正在处理');
      const answer = revision
        ? await api(
            revision.path + (revision.courseware ? '/revisions' : '/commands'), 'POST',
            revision.courseware ? {
              command_id: pending.command, instruction: content,
              conversation_id: id, base_version_no: revision.number,
              expected_state_revision: revision.stateRevision,
            } : {
              command_id: pending.command, action: 'revise', instruction: content,
              expected_revision: revision.stateRevision,
            },
            { 'X-Duxue-Thread-Id': id },
          )
        : await turn(
        {
          thread_id: id,
          command_id: pending.command,
          mode: 'guardian_explain',
          content,
          attachment_keys: keys,
          ...(derived ? { requested_artifacts: [derived.kind] } : {}),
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
      if (visible() && !derived) {
        setDraft('');
        setFiles([]);
      }
      attempts.current.delete(id);
      if (!derived) drafts.current.delete(id);
      if (!alive.current) return;
      if (revision) {
        if (visible()) {
          setResource((current) => current?.artifact_id === revision.id ? { ...current, version: undefined } as Resource : current);
          setArtifactData((current) => current?.id === revision.id ? undefined : current);
          setArtifactEpoch((n) => n + 1);
        }
        return;
      }
      if (answer.courseware_id && visible())
        showResource({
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
        showResource({
          ...answer,
          version: undefined,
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
      inFlight.current.delete(initialId);
      inFlight.current.delete(id);
      setCreating(false);
      status('');
      setOutgoing((old) => {
        const next = { ...old };
        delete next[initialId];
        delete next[id];
        return next;
      });
    }
  }
  function nav(s: string) {
    ++generation.current;
    sectionSet(s);
    showResource();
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
            <WorkbenchIcon path={navigationIcons[i]} />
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
      <main className={['desk', resource && 'split', section === '工作台' && 'workbench',
        wideArtifact && 'paper-wide', mobilePaper && resource && 'paper-active'].filter(Boolean).join(' ')}>
        <header>
          <strong>{section === '工作台' ? threads.find((t) => t.thread_id === tid)?.title || '新对话' : section}</strong>
          {resource && (
            <div className="view-controls">
              <button className="desktop-view" onClick={() => setWideArtifact(!wideArtifact)}>
                {wideArtifact ? '恢复分屏' : '展开产物'}
              </button>
              <button className="mobile-view" onClick={() => setMobilePaper(!mobilePaper)}>
                {mobilePaper ? '返回对话' : '查看产物'}
              </button>
            </div>
          )}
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
                    <button key={r.artifact_id} data-artifact-id={r.artifact_id} onClick={() => showResource(r)}>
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
              <div className="conversation" ref={conversation}>
              {messages.length === 0 && !outgoing[tid] && (
                <div className="work-hero">
                  <h1>今天准备教什么？</h1>
                  <p>直接描述教学需求或上传材料，读学自动规划并生成对应教学资源。</p>
                </div>
              )}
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
                      <span className="message-avatar" aria-hidden="true">{m.role === 'user' ? '你' : '读'}</span>
                      <div className="message-bubble">
                        <Rich text={m.content} />
                        {COURSEWARE_FAILURE_MESSAGES[m.failure_reason] &&
                          <p className="version-note">{COURSEWARE_FAILURE_MESSAGES[m.failure_reason]}</p>}
                        {m.role === 'user' &&
                          m.attachment_keys?.map((_: string, j: number) => (
                            <ImagePreview key={j}
                              src={'/api/v1/conversations/' + tid + '/messages/' + m.message_id + '/images/' + j}
                              alt={'材料第 ' + (j + 1) + ' 页'} />
                          ))}
                        {artifactReferences(m).map((r) => (
                          <button type="button" className="artifact-card" key={r.artifact_id}
                            aria-pressed={resource?.artifact_id === r.artifact_id &&
                              (resource?.version ?? target?.number) === (r.version ?? target?.number)}
                            onClick={() => showResource({ ...r, source: r.artifact_type === 'grading_report' ? source : undefined })}>
                            <span className="artifact-type">
                              <WorkbenchIcon path={artifactIcons[r.artifact_type] || artifactIcons.lesson_pack} />
                              {kinds[r.artifact_type] || '教学资源'}
                            </span>
                            <strong>{r.title || kinds[r.artifact_type]}</strong>
                            <span className="artifact-card-meta">
                              {r.version && <small>v{r.version}</small>}
                              {r.delivery_status && deliveryLabels[r.delivery_status] &&
                                <span className="status-badge" data-status={r.delivery_status}>{deliveryLabels[r.delivery_status]}</span>}
                              {r.verification_status && verificationLabels[r.verification_status] &&
                                <span className="status-badge" data-status={r.verification_status}>{verificationLabels[r.verification_status]}</span>}
                            </span>
                          </button>
                        ))}
                        {!m.courseware_id && (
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
                      </div>
                    </article>
                  );
                })}
              {outgoing[tid] && (
                <article className="user" aria-label="正在发送的消息">
                  <span className="message-avatar" aria-hidden="true">你</span>
                  <div className="message-bubble">
                    <Rich text={outgoing[tid].text} />
                    {outgoing[tid].files.map((file, i) => <FileThumbnail key={i} file={file} />)}
                    <small>正在发送</small>
                  </div>
                </article>
              )}
              {busy && (
                <ProgressBanner
                  current={progress}
                  recent={pendingLogs[tid] || []}
                />
              )}
              {messages.length === 0 && !outgoing[tid] && (
                <div className="starters" aria-label="快捷示例">
                  {starters.map((s) => (
                    <button type="button" className="starter" key={s.title} disabled={busy}
                      onClick={() => { setDraft(s.prompt); promptInput.current?.focus(); }}>
                      <div className="starter-head"><strong>{s.title}</strong><span className="starter-tag">{s.tag}</span></div>
                      <small>{s.desc}</small>
                    </button>
                  ))}
                </div>
              )}
              </div>
              <div
                className="composer"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (!busy && !revisionTarget) add(Array.from(e.dataTransfer.files));
                }}
              >
                {resource && (
                  <div className="focus-context">
                    <div className="composer-modes" role="group" aria-label="发送模式">
                      <button type="button" aria-pressed={editing} disabled={busy} onClick={() => setEditing(true)}>
                        修订当前产物
                      </button>
                      <button type="button" aria-pressed={!editing} disabled={busy} onClick={() => setEditing(false)}>
                        普通对话
                      </button>
                    </div>
                    <p className="composer-mode-description" aria-live="polite">
                      {editing ? (
                        <>
                          <strong>{target?.title || resource.title || '教学资源'}</strong>
                          {target?.number ? ' · v' + target.number : ''}
                          {revisionTarget ? ' · 本条消息将作为修订要求' : ' · 当前版本暂不可修订'}
                        </>
                      ) : '可自由提问或发起新任务。'}
                    </p>
                  </div>
                )}
                <textarea
                  ref={promptInput}
                  aria-label="教学任务"
                  maxLength={revisionTarget?.courseware ? 1200 : 2400}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
                    event.preventDefault();
                    void send();
                  }}
                  value={draft}
                  disabled={busy}
                  onPaste={(e) => {
                    if (!revisionTarget && e.clipboardData.files.length) {
                      e.preventDefault();
                      add(Array.from(e.clipboardData.files));
                    }
                  }}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder={revisionTarget ? "说明要修改的位置和要求" : "说说你想做什么，或上传教学材料"}
                />
                {files.map((f, i) => (
                  <div key={i} className="row">
                    <FileThumbnail file={f} />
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
                    disabled={busy || !!revisionTarget}
                    onClick={() => fileInput.current?.click()}
                  >
                    ＋ 上传材料
                  </button>
                  <button
                    className="primary send"
                    disabled={busy || awaitingArtifact || (editing && !!resource && !revisionTarget) ||
                      (!draft.trim() && !files.length) || (!!revisionTarget && !!files.length)}
                    onClick={() => void send()}
                  >
                    {busy ? progress : revisionTarget ? '提交修订' : resource ? '发送消息' : '开始生成 ↗'}
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
        {resource && (
          <Artifact
            key={resource.artifact_id + ":" + (resource.version || "active")}
            resource={resource}
            reload={artifactEpoch}
            loaded={setArtifactData}
            close={() => showResource()}
            selectVersion={(version) => showResource({ ...resource, version })}
            refresh={() => refresh().catch(fail)}
            derive={(prompt, kind, material) => {
              if (section !== '工作台') {
                sectionSet('工作台');
                active.current.section = '工作台';
              }
              void send({ prompt, kind, files: material ? [material] : [] });
            }}
            editRetryPrompt={(prompt) => {
              if (draft || busy || files.length) return;
              setDraft(prompt);
              sectionSet('工作台');
              setEditing(false);
              setMobilePaper(false);
              setWideArtifact(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
            editInConversation={() => {
              sectionSet('工作台');
              setEditing(true);
              setMobilePaper(false);
              setWideArtifact(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
            retryCourseware={async (prompt) => {
              if (section !== '工作台') {
                sectionSet('工作台');
                active.current.section = '工作台';
              }
              await send({ prompt: prompt.slice(0, 2400), kind: 'interactive_courseware', files: [] });
            }}
          />
        )}
      </main>
    </div>
  );
}
