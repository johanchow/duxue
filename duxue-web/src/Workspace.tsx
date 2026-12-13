import { BrandLogo } from './ui/BrandLogo';
import { chatVisualCaption } from './api/visual';
import { ChatMediaGallery } from './renderers/ChatMediaGallery';
import { useChatTurn } from './features/chat/hooks/useChatTurn';
import { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { Artifact, COURSEWARE_FAILURE_MESSAGES } from './Artifact';
import { Rich } from './renderers/Rich';
import type { Data, Resource } from './api/resources';
import type { StageSelection } from './api/mathstage';
import { ProgressBanner } from './ProgressBanner';
import { APP_DOWNLOAD_URL } from './Landing';
import { FileThumbnail, ImagePreview } from './MaterialPreview';
import { artifactLabels as kinds, artifactReferences, deliveryLabels, verificationLabels } from './workbench';
import { chatPathFor, parseChatThreadId } from './chat-route';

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
    title: '创作「二十四节气」有声儿歌',
    tag: '自由创作',
    desc: '生成节奏儿歌与朗读音频，也支持画原理图、做闪卡',
    prompt: '帮我给小学三年级创作一首《二十四节气》韵律记忆儿歌，带拍手节奏，并配上轻快的朗读音频。',
  },
];

const navigationIcons = [
  'M4 5h16v11H9l-5 4V5Z M8 9h8 M8 12h5',
  'M5 4h14v16H5z M8 8h8 M8 12h8 M8 16h5',
];

const railUtilityIcons = {
  history: 'M12 8v4l3 2 M3.05 11a9 9 0 1 1 .5 4 M3 16v-5h5',
  app: 'M12 3v12m-5-5 5 5 5-5M4 17v3h16v-3',
  bind: 'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71 M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71',
  logout: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4 M16 17l5-5-5-5 M21 12H9',
  rename: 'M12 20h9 M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z',
  trash: 'M3 6h18 M8 6V4h8v2 M19 6l-1 14H6L5 6 M10 11v6 M14 11v6',
  copy: 'M9 9h11v11H9z M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1',
  check: 'M20 6 9 17l-5-5',
  plus: 'M12 5v14 M5 12h14',
};

const revisionSuggestions: Record<string, string[]> = {
  interactive_courseware: ['放慢演示节奏并补充引导提问', '增加一组对比参数切换'],
  lesson_pack: ['补充 2 道分层变式练习题', '精简为 15 分钟课堂板书提纲'],
  grading_report: ['按知识点归类错因并给复习建议', '把错题改写成同类巩固练习'],
  creative_work: ['换成更适合学生朗读的表达', '补充 2 个课堂互动小提问'],
};

const artifactIcons: Record<string, string> = {
  grading_report: 'M6 3h12v18H6z M9 8h6 M9 14l2 2 4-4',
  lesson_pack: 'M4 5h7l1 2 1-2h7v13h-7l-1 2-1-2H4z M12 7v11',
  interactive_courseware: 'M3 5h18v12H3z M8 21h8 M12 17v4 M10 8l5 3-5 3z',
  creative_work: 'M4 4h16v16H4z M6 17l5-6 3 4 2-2 2 4 M16 8h.01',
};

function WorkbenchIcon({ path, size = 18 }: { path: string; size?: number }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={path} />
    </svg>
  );
}

function formatDate(value?: string) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const now = new Date();
  const sameYear = date.getFullYear() === now.getFullYear();
  return date.toLocaleDateString('zh-CN', sameYear
    ? { month: 'numeric', day: 'numeric' }
    : { year: 'numeric', month: 'numeric', day: 'numeric' });
}

export default function Workspace({
  logout,
  bind,
  initialPrompt = '',
  initialThreadId = '',
}: {
  bind: () => void;
  logout: () => Promise<void>;
  initialPrompt?: string;
  initialThreadId?: string;
}) {
  const [section, sectionSet] = useState('工作台'),
    [threads, setThreads] = useState<Data[]>([]),
    [tid, setTid] = useState(''),
    [pickedBlock, setPickedBlock] = useState<StageSelection | null>(null),
    [pickedRevise, setPickedRevise] = useState(true),
    [messages, setMessages] = useState<Data[]>([]),
    [initializing, setInitializing] = useState(true),
    [loadingThread, setLoadingThread] = useState(''),
    [draft, setDraft] = useState(initialPrompt),
    [files, setFiles] = useState<File[]>([]),
    [resource, setResource] = useState<Resource>(),
    [library, setLibrary] = useState<Resource[]>([]),
    [filter, setFilter] = useState(''),
    [libraryQuery, setLibraryQuery] = useState(''),
    [pending, setPending] = useState<Record<string, string>>({}),
    [pendingLogs, setPendingLogs] = useState<Record<string, string[]>>({}),
    [creating, setCreating] = useState(false),
    [error, setError] = useState(''),
    [editing, setEditing] = useState(true),
    [artifactEpoch, setArtifactEpoch] = useState(0),
    [wideArtifact, setWideArtifact] = useState(false),
    [mobilePaper, setMobilePaper] = useState(false),
    [mobileHistoryOpen, setMobileHistoryOpen] = useState(false),
    [sidebarHovered, setSidebarHovered] = useState(false),
    [renamingThread, setRenamingThread] = useState<{ id: string; title: string } | null>(null),
    [deletingThread, setDeletingThread] = useState<Data | null>(null),
    [threadBusy, setThreadBusy] = useState(false),
    [renamingResource, setRenamingResource] = useState<{ item: Resource; title: string } | null>(null),
    [deletingResource, setDeletingResource] = useState<Resource | null>(null),
    [resourceBusy, setResourceBusy] = useState(false),
    [dragging, setDragging] = useState(false),
    [copiedId, setCopiedId] = useState(''),
    [artifactData, setArtifactData] = useState<Data>(),
    [outgoing, setOutgoing] = useState<Record<string, { text: string; files: File[] }>>({});

  const target = artifactData?.id === resource?.artifact_id && artifactData?.requested === resource?.version
    ? artifactData : undefined;
  const revisionTarget = editing && target?.editable ? target : undefined;
  const awaitingArtifact = editing && !!resource && !target;
  const conversation = useRef<HTMLDivElement>(null);
  const scrollThread = useRef(tid);
  const inFlight = useRef(new Set<string>());
  const messageCache = useRef(new Map<string, Data[]>());
  const dragDepth = useRef(0);
  const leaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const deleteThreadDialog = useRef<HTMLDialogElement>(null);
  const deleteResourceDialog = useRef<HTMLDialogElement>(null);

  const sidebarExpanded = sidebarHovered || !!renamingThread || !!deletingThread;

  function showResource(next?: Resource) {
    setResource(next);
    if (next?.artifact_id !== resource?.artifact_id || next?.version !== resource?.version)
      setArtifactData(undefined);
    setEditing(next?.artifact_type !== 'creative_work');
    setWideArtifact(false);
    setMobilePaper(!!next);
    if (next) setMobileHistoryOpen(false);
  }

  useEffect(() => {
    const node = conversation.current;
    const smooth = scrollThread.current === tid && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    scrollThread.current = tid;
    if (node) node.scrollTo({ top: node.scrollHeight, behavior: smooth ? 'smooth' : 'instant' });
  }, [messages.length, outgoing, tid]);

  useEffect(() => {
    if (deletingThread && !deleteThreadDialog.current?.open) {
      deleteThreadDialog.current?.showModal();
    }
  }, [deletingThread]);

  useEffect(() => {
    if (deletingResource && !deleteResourceDialog.current?.open) {
      deleteResourceDialog.current?.showModal();
    }
  }, [deletingResource]);

  const fileInput = useRef<HTMLInputElement>(null),
    promptInput = useRef<HTMLTextAreaElement>(null),
    generation = useRef(0),
    alive = useRef(true);
  const active = useRef({ id: tid, section });
  active.current = { id: tid, section };
  const { drafts, submit, complete } = useChatTurn();
  const busy = creating || !!pending[tid],
    progress = pending[tid] || '准备材料';
  const maxPromptLength = revisionTarget?.courseware ? 1200 : 2400;
  const fail = (e: unknown) => setError((e as Error).message);

  // Auto-grow composer textarea
  useEffect(() => {
    const el = promptInput.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
  }, [draft, tid, section, resource]);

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

  function syncThreadUrl(id: string, mode: 'push' | 'replace' | 'none' = 'push') {
    if (mode === 'none' || typeof window === 'undefined') return;
    const target = chatPathFor(id);
    if (window.location.pathname === target) return;
    if (mode === 'replace') window.history.replaceState(null, '', target);
    else window.history.pushState(null, '', target);
  }

  async function open(id: string, historyMode: 'push' | 'replace' | 'none' = 'push') {
    const n = ++generation.current;
    if (tid) drafts.current.set(tid, { text: draft, files });
    const saved = id ? drafts.current.get(id) : undefined;
    setTid(id);
    syncThreadUrl(id, historyMode);
    showResource();
    setDraft(saved?.text || '');
    setFiles(saved?.files || []);
    setError('');
    sectionSet('工作台');
    setMobileHistoryOpen(false);
    if (!id) {
      setLoadingThread('');
      setMessages([]);
      return;
    }
    const cached = messageCache.current.get(id);
    if (cached) {
      setMessages(cached);
      setLoadingThread('');
    } else {
      setMessages([]);
      setLoadingThread(id);
    }
    try {
      const m = await api('v1/conversations/' + id + '/messages');
      messageCache.current.set(id, m.items);
      if (n === generation.current) {
        setMessages(m.items);
        setLoadingThread('');
      }
    } catch (e) {
      if (n === generation.current) {
        setLoadingThread('');
        fail(e);
      }
    }
  }

  const openRef = useRef(open);
  openRef.current = open;

  useEffect(() => {
    const onPopState = () => {
      const nextId = parseChatThreadId(window.location.pathname);
      if (nextId !== active.current.id) {
        openRef.current(nextId, 'none').catch(fail);
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    alive.current = true;
    const requestedId =
      initialThreadId ||
      (typeof window !== 'undefined' ? parseChatThreadId(window.location.pathname) : '');
    list('v1/conversations')
      .then(async (t) => {
        if (!alive.current) return;
        setThreads(t);
        if (!generation.current) {
          if (requestedId && t.some((item) => item.thread_id === requestedId)) {
            await open(requestedId, 'replace');
          } else if (t.length) {
            await open(t[0].thread_id, 'replace');
          } else if (requestedId) {
            syncThreadUrl('', 'replace');
          }
        }
        if (alive.current) setInitializing(false);
      })
      .catch((e) => {
        if (alive.current) {
          setInitializing(false);
          fail(e);
        }
      });
    refresh().catch(fail);
    return () => {
      alive.current = false;
      if (leaveTimer.current) clearTimeout(leaveTimer.current);
    };
  }, []);

  async function confirmRenameThread() {
    if (!renamingThread) return;
    const title = renamingThread.title.trim();
    if (!title) {
      setRenamingThread(null);
      return;
    }
    setThreadBusy(true);
    setError('');
    try {
      await api('v1/conversations/' + renamingThread.id, 'PATCH', { title });
      setThreads((ts) =>
        ts.map((t) => (t.thread_id === renamingThread.id ? { ...t, title } : t)),
      );
      setRenamingThread(null);
    } catch (e) {
      fail(e);
    } finally {
      setThreadBusy(false);
    }
  }

  async function confirmDeleteThread() {
    if (!deletingThread) return;
    const targetId = deletingThread.thread_id;
    setThreadBusy(true);
    setError('');
    try {
      await api('v1/conversations/' + targetId, 'DELETE');
      messageCache.current.delete(targetId);
      drafts.current.delete(targetId);
      const remaining = threads.filter((t) => t.thread_id !== targetId);
      setThreads(remaining);
      deleteThreadDialog.current?.close();
      setDeletingThread(null);
      if (tid === targetId) {
        if (remaining.length > 0) {
          await open(remaining[0].thread_id, 'replace');
        } else {
          await open('', 'replace');
        }
      }
    } catch (e) {
      fail(e);
    } finally {
      setThreadBusy(false);
    }
  }

  async function mutateLibraryResource(item: Resource, remove: boolean, nextTitle?: string) {
    const path = item.artifact_type === 'interactive_courseware'
      ? 'guardian/courseware/' + item.artifact_id
      : 'v1/artifacts/' + item.artifact_id;
    setResourceBusy(true);
    setError('');
    try {
      let revision = (item as Data).state_revision as number | undefined;
      if (!revision) {
        const snapshot = await api(path);
        revision = snapshot?.state_revision;
      }
      await api(path, remove ? 'DELETE' : 'PATCH', {
        command_id: crypto.randomUUID(),
        expected_state_revision: revision || 1,
        title: remove ? '' : (nextTitle || '').trim(),
      });
      if (remove && resource?.artifact_id === item.artifact_id) {
        showResource();
      }
      await refresh();
      if (remove) {
        deleteResourceDialog.current?.close();
        setDeletingResource(null);
      } else {
        setRenamingResource(null);
      }
    } catch (e) {
      fail(e);
    } finally {
      setResourceBusy(false);
    }
  }

  function copyMessage(id: string, text: string) {
    if (!text) return;
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedId(id);
      setTimeout(() => setCopiedId((cur) => (cur === id ? '' : cur)), 1800);
    }).catch(() => {});
  }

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
    setMessages((m) => {
      const updated = m.map((item) =>
        item.role === 'assistant' && item.message_id === message.message_id
          ? { ...item, courseware_id: d.courseware_id }
          : item,
      );
      if (message.thread_id) messageCache.current.set(message.thread_id, updated);
      return updated;
    });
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
        messageCache.current.set(tid, page.items);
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
    const picked = derived ? null : pickedBlock;
    const revision = derived
      ? undefined
      : revisionTarget ||
        (picked && pickedRevise && target?.courseware && target?.editable && !materials.length
          ? target
          : undefined);
    if (busy || inFlight.current.has(tid) || (!text.trim() && !materials.length)) return;
    if (revision?.courseware && text.trim().length > 1200) {
      setError('课件修订要求最多 1200 字。');
      return;
    }
    if (!derived && (awaitingArtifact || (editing && resource && !revision))) return;
    if (revision && (materials.length || !text.trim())) return;
    const initialId = tid;
    inFlight.current.add(initialId);
    const rawContent = text.trim() || '请处理上传的教学材料';
    const effectiveRevision =
      revision && revision.courseware && picked?.anchorId
        ? { ...revision, targetStepId: picked.anchorId }
        : revision;
    const activeArtifact =
      !derived &&
      !effectiveRevision &&
      resource?.artifact_type === 'interactive_courseware' &&
      artifactData?.id === resource.artifact_id
        ? {
            artifact_id: resource.artifact_id,
            artifact_type: resource.artifact_type,
            ...(typeof (artifactData.current_version?.version_no ?? artifactData.version) === 'number'
              ? { base_version_no: artifactData.current_version?.version_no ?? artifactData.version }
              : {}),
            ...(typeof artifactData.state_revision === 'number'
              ? { expected_state_revision: artifactData.state_revision }
              : {}),
            ...(picked?.anchorId ? { target_anchor_id: picked.anchorId } : {}),
          }
        : undefined;
    const content = picked
      ? effectiveRevision?.targetStepId
        ? rawContent.slice(0, 1200)
        : (
            `【选中课件区块 ${picked.selector}】\n` +
            (picked.textExcerpt ? `原内容：${picked.textExcerpt.slice(0, 120)}\n` : '') +
            `要求：${rawContent}`
          ).slice(0, revision?.courseware ? 1200 : 4000)
      : rawContent;
    if (picked) setPickedBlock(null);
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
        syncThreadUrl(id, 'replace');
        inFlight.current.add(id);
        setOutgoing((old) => ({ ...old, [id]: old[initialId] }));
        setThreads((old) => [t, ...old]);
      }
      setCreating(false);
      status('准备材料');
      const signature = JSON.stringify([
        id, text, derived?.kind, effectiveRevision?.id, effectiveRevision?.stateRevision,
        effectiveRevision?.targetStepId,
        materials.map((f) => [f.name, f.size, f.lastModified]),
      ]);
      const result = await submit({ id, signature, materials, content, revision: effectiveRevision, activeArtifact, kind: derived?.kind,
        status, isAlive: () => alive.current });
      if (!result) return;
      const { keys, answer } = result;
      if (!alive.current) return;
      const history = await api('v1/conversations/' + id + '/messages');
      messageCache.current.set(id, history.items);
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
      complete(id, !derived);
      if (!alive.current) return;
      if (revision) {
        if (visible()) {
          setResource((current) => current?.artifact_id === revision.id ? { ...current, version: undefined } as Resource : current);
          setArtifactData((current) => current?.id === revision.id ? undefined : current);
          setArtifactEpoch((n) => n + 1);
        }
        return;
      }
      if (answer.courseware_id && visible()) {
        if (answer.revision_id) {
          setResource((current) =>
            current?.artifact_id === answer.courseware_id
              ? ({ ...current, version: undefined } as Resource)
              : ({
                  artifact_type: 'interactive_courseware',
                  artifact_id: answer.courseware_id,
                  title: '互动课件',
                } as Resource),
          );
          setArtifactEpoch((n) => n + 1);
        } else {
          showResource({
            artifact_type: 'interactive_courseware',
            artifact_id: answer.courseware_id,
            title: '互动课件',
          });
        }
      }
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
    setMobileHistoryOpen(false);
    if (s === '资源库') refresh().catch(fail);
  }

  function handleSidebarEnter() {
    if (leaveTimer.current) {
      clearTimeout(leaveTimer.current);
      leaveTimer.current = null;
    }
    setSidebarHovered(true);
  }

  function handleSidebarLeave() {
    if (leaveTimer.current) clearTimeout(leaveTimer.current);
    leaveTimer.current = setTimeout(() => {
      setSidebarHovered(false);
      leaveTimer.current = null;
    }, 140);
  }

  const activeThreadTitle = threads.find((t) => t.thread_id === tid)?.title || '新对话';
  const activeSuggestions = revisionTarget
    ? revisionSuggestions[resource?.artifact_type || ''] || revisionSuggestions.lesson_pack
    : [];
  const isThreadLoading = (initializing || (!!loadingThread && loadingThread === tid)) && messages.length === 0 && !outgoing[tid];
  const showEmptyHero = !isThreadLoading && messages.length === 0 && !outgoing[tid];

  const filteredLibrary = library.filter((r) => {
    if (filter && r.artifact_type !== filter) return false;
    const q = libraryQuery.trim().toLowerCase();
    if (q && !(r.title || '').toLowerCase().includes(q)) return false;
    return true;
  });

  function renderHistoryList(onSelectAfter?: () => void) {
    return (
      <div className="history" aria-label="历史对话列表">
        {threads.length === 0 && <p className="history-empty">暂无历史对话</p>}
        {threads.map((t) => {
          if (renamingThread && renamingThread.id === t.thread_id) {
            return (
              <form
                key={t.thread_id}
                className="history-rename-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  void confirmRenameThread();
                }}
              >
                <input
                  aria-label="对话标题"
                  autoFocus
                  maxLength={80}
                  disabled={threadBusy}
                  value={renamingThread.title}
                  onChange={(e) => setRenamingThread({ id: t.thread_id, title: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') setRenamingThread(null);
                  }}
                />
                <button type="submit" className="history-inline-btn" disabled={threadBusy || !renamingThread.title.trim()} aria-label="保存标题">
                  <WorkbenchIcon path={railUtilityIcons.check} size={14} />
                </button>
              </form>
            );
          }
          return (
            <div
              key={t.thread_id}
              className={['history-item', tid === t.thread_id && 'selected'].filter(Boolean).join(' ')}
            >
              <button
                type="button"
                className="history-item-main"
                disabled={creating}
                title={t.title}
                onClick={() => {
                  onSelectAfter?.();
                  open(t.thread_id).catch(fail);
                }}
              >
                <span className="history-title">{t.title}</span>
                {pending[t.thread_id] && <span className="history-dot">生成中</span>}
              </button>
              <div className="history-item-actions">
                <button
                  type="button"
                  className="history-action-btn"
                  aria-label="重命名对话"
                  title="重命名"
                  disabled={creating || threadBusy}
                  onClick={(e) => {
                    e.stopPropagation();
                    setRenamingThread({ id: t.thread_id, title: t.title || '' });
                  }}
                >
                  <WorkbenchIcon path={railUtilityIcons.rename} size={14} />
                </button>
                <button
                  type="button"
                  className="history-action-btn danger"
                  aria-label="删除对话"
                  title="删除对话"
                  disabled={creating || threadBusy}
                  onClick={(e) => {
                    e.stopPropagation();
                    setDeletingThread(t);
                  }}
                >
                  <WorkbenchIcon path={railUtilityIcons.trash} size={14} />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="shell">
      <div className="sidebar-slot">
        <aside
          className={['nav', sidebarExpanded && 'expanded'].filter(Boolean).join(' ')}
          aria-label="主导航"
          onMouseEnter={handleSidebarEnter}
          onMouseLeave={handleSidebarLeave}
        >
          <div className="rail-top">
            <div className="brand" title="知芽 · 教师与家长工作台">
              <BrandLogo />
              <span className="sidebar-brand-text">知芽</span>
            </div>
            <nav className="rail-nav" aria-label="工作区切换">
              {['工作台', '资源库'].map((s, i) => (
                <button
                  type="button"
                  className={['rail-btn', section === s && 'active'].filter(Boolean).join(' ')}
                  key={s}
                  aria-label={s}
                  title={s}
                  onClick={() => nav(s)}
                  disabled={creating}
                >
                  <WorkbenchIcon path={navigationIcons[i]} />
                  <span className="sidebar-label">{s}</span>
                </button>
              ))}
              {section === '工作台' && (
                <button
                  type="button"
                  className={['rail-btn', 'mobile-history-toggle', mobileHistoryOpen && 'active'].filter(Boolean).join(' ')}
                  aria-label="最近对话"
                  aria-expanded={mobileHistoryOpen}
                  title="最近对话"
                  onClick={() => setMobileHistoryOpen((v) => !v)}
                  disabled={creating}
                >
                  <WorkbenchIcon path={railUtilityIcons.history} />
                  <span className="sidebar-label">最近对话</span>
                </button>
              )}
            </nav>
          </div>

          <div className="sidebar-history-section">
            <div className="sidebar-history-rail-icon" aria-hidden="true" title="最近对话">
              <WorkbenchIcon path={railUtilityIcons.history} />
            </div>
            <div className="sidebar-history-body">
              <div className="sidebar-history-head">
                <strong>最近对话</strong>
                <button
                  type="button"
                  className="sidebar-new-btn"
                  disabled={creating}
                  title="新建对话"
                  aria-label="侧栏新建对话"
                  onClick={() => open('').catch(fail)}
                >
                  <WorkbenchIcon path={railUtilityIcons.plus} size={14} />
                </button>
              </div>
              {renderHistoryList()}
            </div>
          </div>

          <div className="rail-bottom">
            <a
              className="rail-btn"
              href={APP_DOWNLOAD_URL}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="下载知芽 App"
              title="下载知芽 App"
            >
              <WorkbenchIcon path={railUtilityIcons.app} />
              <span className="sidebar-label">下载知芽 App</span>
            </a>
            <button
              type="button"
              className="rail-btn"
              aria-label="绑定登录方式"
              title="绑定登录方式"
              onClick={bind}
            >
              <WorkbenchIcon path={railUtilityIcons.bind} />
              <span className="sidebar-label">绑定登录方式</span>
            </button>
            <button
              type="button"
              className="rail-btn"
              aria-label="退出登录"
              title="退出登录"
              onClick={() => logout().catch(fail)}
            >
              <WorkbenchIcon path={railUtilityIcons.logout} />
              <span className="sidebar-label">退出登录</span>
            </button>
          </div>
        </aside>
      </div>

      {mobileHistoryOpen && section === '工作台' && (
        <aside className="history-drawer mobile-only" aria-label="最近对话列表">
          <div className="history-drawer-head">
            <strong>最近对话</strong>
            <button
              type="button"
              className="history-drawer-close"
              aria-label="收起最近对话"
              onClick={() => setMobileHistoryOpen(false)}
            >
              ×
            </button>
          </div>
          {renderHistoryList(() => setMobileHistoryOpen(false))}
        </aside>
      )}

      <dialog
        ref={deleteThreadDialog}
        onClose={() => setDeletingThread(null)}
        aria-label="删除对话"
      >
        <p>确定删除对话「{deletingThread?.title || '未命名对话'}」？删除后无法恢复。</p>
        <div className="tools">
          <button type="button" onClick={() => deleteThreadDialog.current?.close()}>取消</button>
          <button type="button" className="danger-btn" disabled={threadBusy} onClick={() => void confirmDeleteThread()}>
            {threadBusy ? '删除中…' : '确认删除'}
          </button>
        </div>
      </dialog>

      <dialog
        ref={deleteResourceDialog}
        onClose={() => setDeletingResource(null)}
        aria-label="删除资源"
      >
        <p>确定删除「{deletingResource?.title || '教学资源'}」及其历史版本？</p>
        <div className="tools">
          <button type="button" onClick={() => deleteResourceDialog.current?.close()}>取消</button>
          <button
            type="button"
            className="danger-btn"
            disabled={resourceBusy}
            onClick={() => deletingResource && void mutateLibraryResource(deletingResource, true)}
          >
            {resourceBusy ? '删除中…' : '确认删除'}
          </button>
        </div>
      </dialog>

      <main className={['desk', resource && 'split', section === '工作台' && 'workbench',
        wideArtifact && 'paper-wide', mobilePaper && resource && 'paper-active'].filter(Boolean).join(' ')}>
        <header>
          <div className="desk-header-left">
            <div className="desk-title-stack">
              <strong>{section === '工作台' ? activeThreadTitle : section}</strong>
              <span className="desk-subtitle">
                {section === '工作台'
                  ? resource
                    ? '双栏协同 · 对话即可修订右侧产物'
                    : '教师与家长 AI 工作台'
                  : '已保存的批改诊断、教案与互动课件'}
              </span>
            </div>
          </div>
          <div className="desk-header-actions">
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
          </div>
        </header>
        {error && (
          <div className="desk-alert" role="alert">
            <span>{error}</span>
            <button type="button" className="alert-close" aria-label="关闭提示" onClick={() => setError('')}>
              ×
            </button>
          </div>
        )}
        <div className="workbody">
          {section === '资源库' ? (
            <div className="library-shell">
              <div className="library-head">
                <h1>我的资源库</h1>
                <input
                  type="search"
                  className="library-search"
                  aria-label="搜索资源"
                  placeholder="搜索已保存的资源…"
                  value={libraryQuery}
                  onChange={(e) => setLibraryQuery(e.target.value)}
                />
              </div>
              <div className="tools library-filters">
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
                {filteredLibrary.map((r) => {
                  const updated = formatDate((r as Data).updated_at || (r as Data).created_at);
                  if (renamingResource && renamingResource.item.artifact_id === r.artifact_id) {
                    return (
                      <form
                        key={r.artifact_id}
                        className="library-card library-card-editing"
                        onSubmit={(e) => {
                          e.preventDefault();
                          if (renamingResource.title.trim()) {
                            void mutateLibraryResource(r, false, renamingResource.title);
                          }
                        }}
                      >
                        <small>{kinds[r.artifact_type] || '教学资源'}</small>
                        <input
                          aria-label="资源名称"
                          autoFocus
                          maxLength={80}
                          disabled={resourceBusy}
                          value={renamingResource.title}
                          onChange={(e) => setRenamingResource({ item: r, title: e.target.value })}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') setRenamingResource(null);
                          }}
                        />
                        <div className="tools">
                          <button type="submit" className="primary" disabled={resourceBusy || !renamingResource.title.trim()}>
                            保存
                          </button>
                          <button type="button" disabled={resourceBusy} onClick={() => setRenamingResource(null)}>
                            取消
                          </button>
                        </div>
                      </form>
                    );
                  }
                  return (
                    <div key={r.artifact_id} className="library-card">
                      <button
                        type="button"
                        className="library-card-main"
                        data-artifact-id={r.artifact_id}
                        onClick={() => showResource(r)}
                      >
                        <div className="library-card-top">
                          <small>{kinds[r.artifact_type] || '教学资源'}</small>
                          {updated && <span className="library-card-date">{updated}</span>}
                        </div>
                        <h3>{r.title}</h3>
                      </button>
                      <div className="library-card-actions">
                        <button
                          type="button"
                          className="card-action-btn"
                          aria-label="重命名资源"
                          title="重命名"
                          disabled={resourceBusy}
                          onClick={(e) => {
                            e.stopPropagation();
                            setRenamingResource({ item: r, title: r.title || '' });
                          }}
                        >
                          <WorkbenchIcon path={railUtilityIcons.rename} size={14} />
                        </button>
                        <button
                          type="button"
                          className="card-action-btn danger"
                          aria-label="删除资源"
                          title="删除"
                          disabled={resourceBusy}
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeletingResource(r);
                          }}
                        >
                          <WorkbenchIcon path={railUtilityIcons.trash} size={14} />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
              {filteredLibrary.length === 0 && (
                <p className="library-empty">
                  {libraryQuery.trim() ? '未找到匹配的教学资源。' : '此处显示主动保存的教学资源。'}
                </p>
              )}
            </div>
          ) : (
            <>
              <div className="conversation" ref={conversation}>
                {isThreadLoading && (
                  <div className="conversation-skeleton" role="status" aria-label="正在加载对话">
                    <div className="skeleton-row user"><span className="skeleton-bar short" /></div>
                    <div className="skeleton-row assistant">
                      <span className="skeleton-bar long" />
                      <span className="skeleton-bar medium" />
                    </div>
                  </div>
                )}
                {showEmptyHero && (
                  <div className="work-hero">
                    <h1>今天准备教什么？</h1>
                    <p>直接描述教学需求或上传材料，知芽自动规划并生成对应教学资源。</p>
                  </div>
                )}
                {messages.map((m, i) => {
                  const prev = messages[i - 1],
                    msgKey = m.message_id || String(i),
                    source = prev?.attachment_keys?.length
                      ? '/api/v1/conversations/' +
                        tid +
                        '/messages/' +
                        prev.message_id +
                        '/images/'
                      : undefined;
                  return (
                    <article className={m.role} key={msgKey}>
                      <span className="message-avatar" aria-hidden="true">{m.role === 'user' ? '你' : <BrandLogo />}</span>
                      <div className="message-bubble">
                        {m.role === 'assistant' && (
                          <div className="message-meta-row">
                            <span className="message-sender">知芽助手</span>
                            {typeof m.content === 'string' && m.content.trim() && (
                              <button
                                type="button"
                                className="message-copy-btn"
                                aria-label="复制回复内容"
                                onClick={() => copyMessage(msgKey, m.content)}
                              >
                                <WorkbenchIcon
                                  path={copiedId === msgKey ? railUtilityIcons.check : railUtilityIcons.copy}
                                  size={13}
                                />
                                <span>{copiedId === msgKey ? '已复制' : '复制'}</span>
                              </button>
                            )}
                          </div>
                        )}
                        <Rich text={m.content} />
                        {chatVisualCaption(m.visual) && <p>{chatVisualCaption(m.visual)}</p>}
                        {m.media && <ChatMediaGallery media={m.media} />}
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
                {showEmptyHero && (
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
              <div className="composer-wrap">
                {activeSuggestions.length > 0 && !busy && (
                  <div className="suggestion-chips" aria-label="快捷修订建议">
                    {activeSuggestions.map((tip) => (
                      <button
                        type="button"
                        key={tip}
                        className="suggestion-chip"
                        onClick={() => {
                          setDraft(tip);
                          promptInput.current?.focus();
                        }}
                      >
                        ✦ {tip}
                      </button>
                    ))}
                  </div>
                )}
                <div
                  className={['composer', dragging && 'dragging'].filter(Boolean).join(' ')}
                  onDragEnter={(e) => {
                    e.preventDefault();
                    if (busy || revisionTarget) return;
                    dragDepth.current += 1;
                    setDragging(true);
                  }}
                  onDragOver={(e) => {
                    e.preventDefault();
                  }}
                  onDragLeave={(e) => {
                    e.preventDefault();
                    dragDepth.current = Math.max(0, dragDepth.current - 1);
                    if (dragDepth.current === 0) setDragging(false);
                  }}
                  onDrop={(e) => {
                    e.preventDefault();
                    dragDepth.current = 0;
                    setDragging(false);
                    if (!busy && !revisionTarget) add(Array.from(e.dataTransfer.files));
                  }}
                >
                  {dragging && (
                    <div className="composer-drop-hint" aria-live="polite">
                      松开以上传教学材料（JPG / PNG / WebP，最多 4 张）
                    </div>
                  )}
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
                  {pickedBlock && (
                    <div className="row" role="status" style={{ padding: '6px 10px', marginBottom: '6px', background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: '8px', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                      <small style={{ color: '#1d4ed8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        <strong>
                          @{pickedBlock.anchorKind === 'formula'
                            ? '公式'
                            : pickedBlock.anchorKind === 'svg'
                              ? 'SVG标注'
                              : pickedBlock.anchorKind === 'stage'
                                ? '互动舞台'
                                : pickedBlock.anchorKind === 'text'
                                  ? '文字'
                                  : '区块'}
                          {' '}
                          {pickedBlock.anchorId || pickedBlock.selector}
                        </strong>
                        {pickedBlock.textExcerpt ? ` · ${pickedBlock.textExcerpt.slice(0, 60)}` : ''}
                      </small>
                      <div className="row" style={{ gap: '6px', alignItems: 'center', flexShrink: 0 }}>
                        {target?.courseware && target?.editable && (
                          <button
                            type="button"
                            onClick={() => setPickedRevise((v) => !v)}
                            title="切换直接修订当前课件，或仅在对话中追问"
                          >
                            {pickedRevise ? '模式：修订当前课件' : '模式：仅追问'}
                          </button>
                        )}
                        <button
                          type="button"
                          aria-label="移除选中区块"
                          onClick={() => setPickedBlock(null)}
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  )}
                  <textarea
                    ref={promptInput}
                    aria-label="教学任务"
                    maxLength={maxPromptLength}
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
                    placeholder={revisionTarget ? '说明要修改的位置和要求' : '说说你想做什么，或拖拽/粘贴教学材料'}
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
                      type="button"
                      className="composer-upload-btn"
                      disabled={busy || !!revisionTarget}
                      onClick={() => fileInput.current?.click()}
                    >
                      ＋ 上传材料
                    </button>
                    <span className="composer-hint">
                      {draft.length > maxPromptLength * 0.75
                        ? `${draft.length} / ${maxPromptLength}`
                        : 'Enter 发送 · Shift+Enter 换行'}
                    </span>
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
              </div>
            </>
          )}
        </div>
        {resource && (
          <Artifact
            key={resource.artifact_id + ':' + (resource.version || 'active')}
            resource={resource}
            reload={artifactEpoch}
            loaded={(snapshot) => {
              setArtifactData(snapshot);
              const shortTitle = typeof snapshot?.title === 'string' ? snapshot.title.trim() : '';
              if (
                tid &&
                resource?.artifact_type === 'interactive_courseware' &&
                snapshot?.status === 'ready' &&
                shortTitle &&
                shortTitle.length <= 40
              ) {
                const currentThread = threads.find((t) => t.thread_id === tid);
                const curTitle = String(currentThread?.title || '').trim();
                if (!curTitle || curTitle === '新对话' || curTitle.length > 28) {
                  void api('v1/conversations/' + tid, 'PATCH', { title: shortTitle })
                    .then(() =>
                      setThreads((list) =>
                        list.map((t) => (t.thread_id === tid ? { ...t, title: shortTitle } : t)),
                      ),
                    )
                    .catch(() => {});
                }
              }
            }}
            onPickBlock={(sel) => {
              setPickedBlock(sel);
              setPickedRevise(true);
              setEditing(false);
              sectionSet('工作台');
              setMobilePaper(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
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
