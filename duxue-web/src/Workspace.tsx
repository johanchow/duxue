import { ReportAnswer } from './features/chat/ReportAnswer';
import { Tasks, TaskProposal } from './features/tasks/Tasks';
import dynamic from 'next/dynamic';
import { DeliveryView } from './features/artifact/DeliveryView';
import { useDeliveryQueue } from './features/artifact/useDeliveryQueue';
import { MentionMenu, type MentionMenuHandle, type Selection } from './features/chat/MaterialPicker';
import { findMentionQuery, stripMentionTrigger, type MentionTrigger } from './features/chat/mention';
import { StarterIcon } from './ui/StarterIcon';
import { BrandLogo } from './ui/BrandLogo';
import { chatVisualCaption } from './api/visual';
import { ChatMediaGallery } from './renderers/ChatMediaGallery';
import { useChatTurn } from './features/chat/hooks/useChatTurn';
import { useEffect, useRef, useState } from 'react';
import { LanguageToggle, useI18n } from './i18n';
import { api } from './api';
import { Artifact, COURSEWARE_FAILURE_MESSAGES } from './Artifact';
import { Rich } from './renderers/Rich';
import type { Data, Resource } from './api/resources';
import type { StageReader, StageSelection } from './api/mathstage';
import { ProgressBanner } from './ProgressBanner';
import { APP_DOWNLOAD_URL } from './Landing';
import { FileThumbnail, ImagePreview } from './MaterialPreview';
import {
  artifactReferences,
  hasPendingDelivery,
  defaultEditingOnArtifactOpen,
  getArtifactLabels,
  getCoursewareFailureMessages,
  getDeliveryLabels,
  getVerificationLabels,
} from './workbench';
import { chatPathFor, parseChatThreadId } from './chat-route';

const LiveTalk = dynamic(() => import('./features/chat/LiveTalk').then(m => m.LiveTalk), { ssr: false });

const startersZh = [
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

const startersEn = [
  {
    title: 'Grade Homework & Diagnose Errors',
    tag: 'Grading',
    desc: 'Upload worksheet photos to verify steps and diagnose mistakes',
    prompt: 'Please grade this worksheet, explain each mistake, and flag items needing review.',
  },
  {
    title: 'Prepare a Pythagorean Theorem Lesson',
    tag: 'Lesson Pack',
    desc: 'Generate a focused lesson plan with verified practice variants',
    prompt: 'Prepare a 15-minute Pythagorean Theorem review lesson for 8th grade with 2 practice variants.',
  },
  {
    title: 'Turn a Problem into an Interactive Stage',
    tag: 'Interactive Stage',
    desc: 'Step-by-step interactive visuals with live controls and fullscreen mode',
    prompt: 'Build an interactive Pythagorean Theorem lesson with draggable triangle sides for class demo.',
  },
  {
    title: 'Create a Rhythm Song & Study Cards',
    tag: 'Creative Studio',
    desc: 'Generate study songs, diagrams, flashcards, and visual explanations',
    prompt: 'Create a fun memory chant for elementary students about the water cycle with visual flashcards.',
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

const revisionSuggestionsZh: Record<string, string[]> = {
  interactive_courseware: ['放慢演示节奏并补充引导提问', '增加一组对比参数切换'],
  lesson_pack: ['补充 2 道分层变式练习题', '精简为 15 分钟课堂板书提纲'],
  grading_report: ['按知识点归类错因并给复习建议', '把错题改写成同类巩固练习'],
  creative_work: ['换成更适合学生朗读的表达', '补充 2 个课堂互动小提问'],
};

const revisionSuggestionsEn: Record<string, string[]> = {
  interactive_courseware: ['Slow down the pacing and add guiding questions', 'Add a parameter comparison toggle'],
  lesson_pack: ['Add 2 scaffolded variant practice problems', 'Condense into a 15-minute board outline'],
  grading_report: ['Group errors by concept and add review tips', 'Turn mistakes into similar practice problems'],
  creative_work: ['Make the phrasing easier to read aloud', 'Add 2 quick classroom interaction prompts'],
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

function formatDate(value?: string, locale = 'zh-CN') {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const now = new Date();
  const sameYear = date.getFullYear() === now.getFullYear();
  return date.toLocaleDateString(locale, sameYear
    ? { month: 'numeric', day: 'numeric' }
    : { year: 'numeric', month: 'numeric', day: 'numeric' });
}

type WorkspaceSection = 'workbench' | 'library';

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
  const [liveThread, setLiveThread] = useState('');
  const { locale, isEn, t, pick } = useI18n();
  const kinds = getArtifactLabels(locale);
  const deliveryLabels = getDeliveryLabels(locale);
  const verificationLabels = getVerificationLabels(locale);
  const failureMessages = getCoursewareFailureMessages(locale);
  const starters = isEn ? startersEn : startersZh;
  const revisionSuggestions = isEn ? revisionSuggestionsEn : revisionSuggestionsZh;
  const [section, sectionSet] = useState<WorkspaceSection>('workbench'),
    [threads, setThreads] = useState<Data[]>([]),
    [tid, setTid] = useState(''),
    [pickedBlock, setPickedBlock] = useState<StageSelection | null>(null),
    [pickedRevise, setPickedRevise] = useState(true),
    [messages, setMessages] = useState<Data[]>([]),
    [initializing, setInitializing] = useState(true),
    [loadingThread, setLoadingThread] = useState(''),
    [selections, setSelections] = useState<Selection[]>([]),
    [choosing, setChoosing] = useState(false),
    [mentionTrigger, setMentionTrigger] = useState<MentionTrigger | null>(null),
    [dismissedAt, setDismissedAt] = useState<number | null>(null),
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
    [editing, setEditing] = useState(false),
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

  const [selection, setSelection] = useState<{id: string; anchor: string; index: number; version: number}>();
  const target = artifactData?.id === resource?.artifact_id && artifactData?.requested === resource?.version
    ? artifactData : undefined;
  const revisionTarget: Data | undefined = editing && target?.editable
    ? selection ? {...target, blockTarget: {ref_type: 'artifact', ref_id: selection.id,
        version: selection.version, anchor_id: selection.anchor}} : target
    : undefined;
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
    setSelection(undefined);
    setResource(next);
    if (next?.artifact_id !== resource?.artifact_id || next?.version !== resource?.version)
      setArtifactData(undefined);
    setEditing(defaultEditingOnArtifactOpen(next?.artifact_type));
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
    composerRef = useRef<HTMLDivElement>(null),
    mentionRef = useRef<MentionMenuHandle>(null),
    generation = useRef(0),
    alive = useRef(true);
  const snapshotRef = useRef<StageReader | null>(null);
  const active = useRef({ id: tid, section });
  active.current = { id: tid, section };
  const { drafts, submit, complete } = useChatTurn();
  const busy = creating || !!pending[tid],
    progress = pending[tid] || pick('准备材料', 'Preparing materials');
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

  const {
    deliveryQueue, queueDraft, restored, ordering, instruction, setInstruction,
    suggestOrder, moveEarlier, clearQueue, openDelivery, startQueue,
    navigateDeliveryQueue, closeDelivery, toggleQueueDraft,
  } = useDeliveryQueue(setError);

  function syncThreadUrl(id: string, mode: 'push' | 'replace' | 'none' = 'push') {
    if (mode === 'none' || typeof window === 'undefined') return;
    const target = chatPathFor(id);
    if (window.location.pathname === target) return;
    const nextUrl = target + window.location.search;
    if (mode === 'replace') window.history.replaceState(null, '', nextUrl);
    else window.history.pushState(null, '', nextUrl);
  }

  async function open(id: string, historyMode: 'push' | 'replace' | 'none' = 'push') {
    const n = ++generation.current;
    if (tid) drafts.current.set(tid, { text: draft, files, selections });
    const saved = id ? drafts.current.get(id) : undefined;
    setTid(id);
    syncThreadUrl(id, historyMode);
    showResource();
    setDraft(saved?.text || '');
    setFiles(saved?.files || []);
    setSelections(saved?.selections || []);
    setChoosing(false);
    setError('');
    sectionSet('workbench');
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
    const syncFromLocation = () => {
      const nextId = parseChatThreadId(window.location.pathname);
      if (nextId !== active.current.id) {
        openRef.current(nextId, 'none').catch(fail);
      }
    };
    window.addEventListener('popstate', syncFromLocation);
    return () => window.removeEventListener('popstate', syncFromLocation);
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
      files.length + input.length > 8
    ) {
      setError(
        pick(
          '每次最多 8 张 JPG、PNG 或 WebP 图片，每张不超过 10 MB。',
          'Up to 8 JPG, PNG, or WebP images per turn, max 10 MB each.',
        ),
      );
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
      active.current.section !== 'workbench'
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

  const refreshingDelivery = messages.some(hasPendingDelivery);

  useEffect(() => {
    if (!tid || !refreshingDelivery || section !== 'workbench') return;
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

  async function send(derived?: { prompt: string; refs: Data[]; kind: string }, askStage = false) {
    const text = derived?.prompt ?? draft;
    const materials = derived ? [] : files;
    const materialRefs = derived?.refs ?? selections.map(s => s.ref);
    const picked = derived || materialRefs.length ? null : pickedBlock;
    const revision = derived
      ? undefined
      : revisionTarget ||
        (picked && pickedRevise && target?.courseware && target?.editable && !materials.length
          ? target
          : undefined);
    if (busy || inFlight.current.has(tid) || (!text.trim() && !materials.length)) return;
    if (revision?.courseware && text.trim().length > 1200) {
      setError(
        pick('课件修订要求最多 1200 字。', 'Courseware revision requests can be at most 1200 characters.'),
      );
      return;
    }
    if (!derived && (awaitingArtifact || (editing && resource && !revision))) return;
    if (revision && selection && (revision.id !== selection.id || revision.number !== selection.version)) {
      setError(pick('版本已变更，请重新选择片段', 'Version changed. Select a block again.'));
      return;
    }
    if (revision && !selection && materialRefs.length) {
      setError(pick('引用材料请切换到普通对话', 'Switch to chat to use references'));
      return;
    }
    if (revision && (materials.length || !text.trim())) return;
    const initialId = tid;
    inFlight.current.add(initialId);
    const rawContent =
      text.trim() || pick('请处理上传的教学材料', 'Please process the uploaded teaching materials.');
    const effectiveRevision =
      revision && revision.courseware && picked?.anchorId
        ? { ...revision, targetStepId: picked.anchorId }
        : revision;
    const activeArtifact =
      !derived &&
      !materialRefs.length && !effectiveRevision &&
      resource?.artifact_type === 'interactive_courseware' &&
      artifactData?.id === resource.artifact_id
        ? {
            artifact_id: resource.artifact_id,
            artifact_type: resource.artifact_type,
            ...(typeof artifactData.number === 'number'
              ? { base_version_no: artifactData.number }
              : {}),
            ...(!askStage && typeof artifactData.stateRevision === 'number'
              ? { expected_state_revision: artifactData.stateRevision }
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
      active.current.id === id && active.current.section === 'workbench';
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
      status(pick('准备材料', 'Preparing materials'));
      const reader = askStage ? snapshotRef.current : null;
      const snapshot = reader && activeArtifact && !materials.length &&
        reader.id === activeArtifact.artifact_id && reader.version === activeArtifact.base_version_no
        ? await reader.read() : undefined;
      const stageObservation = snapshot && reader && reader === snapshotRef.current && visible()
        ? { thread_id: id, artifact_id: reader.id, version: reader.version, ...snapshot }
        : undefined;
      const signature = JSON.stringify([
        id, text, stageObservation, materialRefs, derived?.kind, effectiveRevision?.id, effectiveRevision?.stateRevision,
        effectiveRevision?.targetStepId, effectiveRevision?.blockTarget,
        materials.map((f) => [f.name, f.size, f.lastModified]),
      ]);
      const result = await submit({ id, signature, materials, materialRefs, content, revision: effectiveRevision, activeArtifact, stageObservation, kind: derived?.kind,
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
        setSelections([]);
      }
      complete(id, !derived);
      if (!alive.current) return;
      if (revision) {
        if (visible()) {
          setSelection(undefined);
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

  function nav(s: WorkspaceSection) {
    ++generation.current;
    sectionSet(s);
    showResource();
    setError('');
    setMobileHistoryOpen(false);
    if (s === 'library') refresh().catch(fail);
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

  const activeThreadTitle =
    threads.find((t) => t.thread_id === tid)?.title || pick('新对话', 'New Chat');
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
      <div className="history" aria-label={pick('历史对话列表', 'Conversation history')}>
        {threads.length === 0 && (
          <p className="history-empty">{pick('暂无历史对话', 'No conversations yet')}</p>
        )}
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
                  aria-label={pick('对话标题', 'Conversation title')}
                  autoFocus
                  maxLength={80}
                  disabled={threadBusy}
                  value={renamingThread.title}
                  onChange={(e) => setRenamingThread({ id: t.thread_id, title: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') setRenamingThread(null);
                  }}
                />
                <button type="submit" className="history-inline-btn" disabled={threadBusy || !renamingThread.title.trim()} aria-label={pick('保存标题', 'Save title')}>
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
                {pending[t.thread_id] && <span className="history-dot">{pick('生成中', 'Generating')}</span>}
              </button>
              <div className="history-item-actions">
                <button
                  type="button"
                  className="history-action-btn"
                  aria-label={pick('重命名对话', 'Rename conversation')}
                  title={pick('重命名', 'Rename')}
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
                  aria-label={pick('删除对话', 'Delete conversation')}
                  title={pick('删除对话', 'Delete')}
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

  if (deliveryQueue && deliveryQueue.items.length > 0)
    return (
      <DeliveryView
        restored={restored}
        queue={deliveryQueue.items}
        index={deliveryQueue.index}
        onNavigate={navigateDeliveryQueue}
        close={closeDelivery}
      />
    );
  const mentionOpen = (choosing || Boolean(mentionTrigger)) && !busy && selections.length < 12;

  function syncMention(nextText: string, caret: number | null) {
    if (busy || selections.length >= 12 || caret == null) {
      setMentionTrigger(null);
      return;
    }
    const found = findMentionQuery(nextText, caret);
    if (!found) {
      setMentionTrigger(null);
      if (dismissedAt !== null) setDismissedAt(null);
      return;
    }
    if (found.start === dismissedAt) {
      setMentionTrigger(null);
      return;
    }
    setChoosing(false);
    setMentionTrigger(found);
  }

  function closeMention() {
    if (mentionTrigger) setDismissedAt(mentionTrigger.start);
    setChoosing(false);
    setMentionTrigger(null);
  }

  function handleSelectMention(s: Selection) {
    if (!selection) setEditing(false);
    setPickedBlock(null);
    setSelections((old) =>
      old.some((item) => JSON.stringify(item.ref) === JSON.stringify(s.ref)) ? old : [...old, s],
    );
    if (mentionTrigger) {
      const stripped = stripMentionTrigger(draft, mentionTrigger);
      setDraft(stripped.text);
      setMentionTrigger(null);
      setDismissedAt(null);
      requestAnimationFrame(() => {
        promptInput.current?.focus();
        promptInput.current?.setSelectionRange(stripped.caret, stripped.caret);
      });
    } else {
      setChoosing(false);
      requestAnimationFrame(() => promptInput.current?.focus());
    }
  }

  return (
    <div className="shell">
      <div className="sidebar-slot">
        <aside
          className={['nav', sidebarExpanded && 'expanded'].filter(Boolean).join(' ')}
          aria-label={pick('主导航', 'Main navigation')}
          onMouseEnter={handleSidebarEnter}
          onMouseLeave={handleSidebarLeave}
        >
          <div className="rail-top">
            <div className="brand" title={pick('知芽 · 教师与家长工作台', 'Zhiya · AI Teaching Studio')}>
              <BrandLogo />
              <span className="sidebar-brand-text">{t('brandName')}</span>
            </div>
            <nav className="rail-nav" aria-label={pick('工作区切换', 'Workspace navigation')}>
              {(['workbench', 'library'] as const).map((s, i) => {
                const label = s === 'workbench' ? t('sectionWorkbench') : t('sectionLibrary');
                return (
                  <button
                    type="button"
                    className={['rail-btn', section === s && 'active'].filter(Boolean).join(' ')}
                    key={s}
                    aria-label={label}
                    title={label}
                    onClick={event => {
                      if (event.detail > 0) {
                        event.currentTarget.blur();
                        setSidebarHovered(false);
                      }
                      nav(s);
                    }}
                    disabled={creating}
                  >
                    <WorkbenchIcon path={navigationIcons[i]} />
                    <span className="sidebar-label">{label}</span>
                  </button>
                );
              })}
              <Tasks thread={tid || ''} openThread={open} />
              {section === 'workbench' && (
                <button
                  type="button"
                  className={['rail-btn', 'mobile-history-toggle', mobileHistoryOpen && 'active'].filter(Boolean).join(' ')}
                  aria-label={pick('最近对话', 'Recent Chats')}
                  aria-expanded={mobileHistoryOpen}
                  title={pick('最近对话', 'Recent Chats')}
                  onClick={() => setMobileHistoryOpen((v) => !v)}
                  disabled={creating}
                >
                  <WorkbenchIcon path={railUtilityIcons.history} />
                  <span className="sidebar-label">{pick('最近对话', 'Recent Chats')}</span>
                </button>
              )}
            </nav>
          </div>

          <div className="sidebar-history-section">
            <div className="sidebar-history-rail-icon" aria-hidden="true" title={pick('最近对话', 'Recent Chats')}>
              <WorkbenchIcon path={railUtilityIcons.history} />
            </div>
            <div className="sidebar-history-body">
              <div className="sidebar-history-head">
                <strong>{pick('最近对话', 'Recent Chats')}</strong>
                <button
                  type="button"
                  className="sidebar-new-btn"
                  disabled={creating}
                  title={pick('新建对话', 'New Chat')}
                  aria-label={pick('侧栏新建对话', 'New Chat')}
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
              aria-label={pick('下载知芽 App', 'Download Zhiya App')}
              title={pick('下载知芽 App', 'Download Zhiya App')}
            >
              <WorkbenchIcon path={railUtilityIcons.app} />
              <span className="sidebar-label">{pick('下载知芽 App', 'Download App')}</span>
            </a>
            <button
              type="button"
              className="rail-btn"
              aria-label={pick('绑定登录方式', 'Link Sign-in Method')}
              title={pick('绑定登录方式', 'Link Sign-in Method')}
              onClick={bind}
            >
              <WorkbenchIcon path={railUtilityIcons.bind} />
              <span className="sidebar-label">{pick('绑定登录方式', 'Link Account')}</span>
            </button>
            <button
              type="button"
              className="rail-btn"
              aria-label={t('navSignOut')}
              title={t('navSignOut')}
              onClick={() => logout().catch(fail)}
            >
              <WorkbenchIcon path={railUtilityIcons.logout} />
              <span className="sidebar-label">{t('navSignOut')}</span>
            </button>
          </div>
        </aside>
      </div>

      {mobileHistoryOpen && section === 'workbench' && (
        <aside className="history-drawer mobile-only" aria-label={pick('最近对话列表', 'Recent conversations')}>
          <div className="history-drawer-head">
            <strong>{pick('最近对话', 'Recent Chats')}</strong>
            <button
              type="button"
              className="history-drawer-close"
              aria-label={pick('收起最近对话', 'Close recent chats')}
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
        aria-label={pick('删除对话', 'Delete conversation')}
      >
        <p>
          {pick(
            `确定删除对话「${deletingThread?.title || '未命名对话'}」？删除后无法恢复。`,
            `Delete conversation "${deletingThread?.title || 'Untitled'}"? This cannot be undone.`,
          )}
        </p>
        <div className="tools">
          <button type="button" onClick={() => deleteThreadDialog.current?.close()}>{pick('取消', 'Cancel')}</button>
          <button type="button" className="danger-btn" disabled={threadBusy} onClick={() => void confirmDeleteThread()}>
            {threadBusy ? pick('删除中…', 'Deleting…') : pick('确认删除', 'Delete')}
          </button>
        </div>
      </dialog>

      <dialog
        ref={deleteResourceDialog}
        onClose={() => setDeletingResource(null)}
        aria-label={pick('删除资源', 'Delete resource')}
      >
        <p>
          {pick(
            `确定删除「${deletingResource?.title || '教学资源'}」及其历史版本？`,
            `Delete "${deletingResource?.title || 'Resource'}" and all its versions?`,
          )}
        </p>
        <div className="tools">
          <button type="button" onClick={() => deleteResourceDialog.current?.close()}>{pick('取消', 'Cancel')}</button>
          <button
            type="button"
            className="danger-btn"
            disabled={resourceBusy}
            onClick={() => deletingResource && void mutateLibraryResource(deletingResource, true)}
          >
            {resourceBusy ? pick('删除中…', 'Deleting…') : pick('确认删除', 'Delete')}
          </button>
        </div>
      </dialog>

      <main className={['desk', resource && 'split', section === 'workbench' && 'workbench',
        wideArtifact && 'paper-wide', mobilePaper && resource && 'paper-active'].filter(Boolean).join(' ')}>
        <header>
          <div className="desk-header-left">
            <div className="desk-title-stack">
              <strong>{section === 'workbench' ? activeThreadTitle : t('sectionLibrary')}</strong>
              <span className="desk-subtitle">
                {section === 'workbench'
                  ? resource
                    ? pick('双栏协同 · 对话即可修订右侧产物', 'Split view · Chat to revise the artifact on the right')
                    : pick('教师与家长 AI 工作台', 'AI Teaching Workspace for Teachers & Parents')
                  : pick('已保存的批改诊断、教案与互动课件', 'Saved grading reports, lesson packs, and interactive stages')}
              </span>
            </div>
          </div>
          <div className="desk-header-actions">
            <LanguageToggle />
            {resource && (
              <div className="view-controls">
                <button className="desktop-view" onClick={() => setWideArtifact(!wideArtifact)}>
                  {wideArtifact ? pick('恢复分屏', 'Split View') : pick('展开产物', 'Expand')}
                </button>
                <button className="mobile-view" onClick={() => setMobilePaper(!mobilePaper)}>
                  {mobilePaper ? pick('返回对话', 'Back to Chat') : pick('查看产物', 'View Artifact')}
                </button>
              </div>
            )}
            {section === 'workbench' && (
              <button disabled={creating} onClick={() => open('').catch(fail)}>
                {pick('＋ 新建对话', '+ New Chat')}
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
          {section === 'library' ? (
            <div className="library-shell">
              <div className="library-head">
                <h1>{pick('我的资源库', 'My Library')}</h1>
                <input
                  type="search"
                  className="library-search"
                  aria-label={pick('搜索资源', 'Search resources')}
                  placeholder={pick('搜索已保存的资源…', 'Search saved resources…')}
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
                    {kinds[k] || pick('全部资源', 'All')}
                  </button>
                ))}
              </div>
              {queueDraft.length > 0 && (
                <div className="library-queue-bar" role="region" aria-label={pick('连讲播放队列', 'Delivery playback queue')}>
                  <div className="library-queue-items">
                    {queueDraft.map((item, idx) => (
                      <span key={item.artifact_id} className="library-queue-chip">
                        <span className="library-queue-order">{idx + 1}.</span>
                        <span className="library-queue-title">{item.title || pick('教学资源', 'Resource')}</span>
                        {idx > 0 && (
                          <button
                            type="button"
                            className="library-queue-chip-btn"
                            aria-label={pick('上移', 'Move up')}
                            title={pick('上移', 'Move up')}
                            onClick={() => moveEarlier(idx)}
                          >
                            ↑
                          </button>
                        )}
                        <button
                          type="button"
                          className="library-queue-chip-btn"
                          aria-label={pick('移出队列', 'Remove from queue')}
                          title={pick('移出队列', 'Remove')}
                          onClick={() => toggleQueueDraft(item)}
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="library-queue-actions">
                    {queueDraft.length > 1 && <>
                      <input aria-label={pick('排序要求', 'Order instructions')}
                        placeholder={pick('由浅入深，先讲前置知识', 'Prerequisites first')}
                        maxLength={400} value={instruction}
                        onChange={e => setInstruction(e.target.value)} />
                      <button type="button" onClick={suggestOrder} disabled={ordering}>
                        {ordering ? pick('排序中…', 'Ordering…') : pick('AI 排序', 'AI order')}
                      </button>
                    </>}
                    <button
                      type="button"
                      onClick={clearQueue}
                    >
                      {pick('清空', 'Clear')}
                    </button>
                    <button
                      type="button"
                      className="primary"
                      onClick={startQueue}
                      disabled={ordering}
                    >
                      {pick(`连续讲解 (${queueDraft.length})`, `Present Queue (${queueDraft.length})`)}
                    </button>
                  </div>
                </div>
              )}
              <div className="cards">
                {filteredLibrary.map((r) => {
                  const updated = formatDate((r as Data).updated_at || (r as Data).created_at, locale);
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
                        <small>{kinds[r.artifact_type] || pick('教学资源', 'Resource')}</small>
                        <input
                          aria-label={pick('资源名称', 'Resource name')}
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
                            {pick('保存', 'Save')}
                          </button>
                          <button type="button" disabled={resourceBusy} onClick={() => setRenamingResource(null)}>
                            {pick('取消', 'Cancel')}
                          </button>
                        </div>
                      </form>
                    );
                  }
                  const queuePos = queueDraft.findIndex((x) => x.artifact_id === r.artifact_id);
                  const queued = queuePos >= 0;
                  return (
                    <div
                      key={r.artifact_id}
                      className={['library-card', queued && 'library-card-selected'].filter(Boolean).join(' ')}
                    >
                      <button
                        type="button"
                        className="library-card-main"
                        data-artifact-id={r.artifact_id}
                        onClick={() => showResource({ ...r, version: undefined })}
                      >
                        <div className="library-card-top">
                          <small>{kinds[r.artifact_type] || pick('教学资源', 'Resource')}</small>
                          {updated && <span className="library-card-date">{updated}</span>}
                        </div>
                        <h3>{r.title}</h3>
                      </button>
                      <div className="library-card-actions">
                        <label
                          className="library-card-check"
                          title={pick('加入连讲队列', 'Add to delivery queue')}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="checkbox"
                            checked={queued}
                            aria-label={pick(`选择「${r.title || '教学资源'}」加入连讲队列`, `Select ${r.title || 'resource'} for queue`)}
                            onChange={() => toggleQueueDraft(r)}
                          />
                          <span>{queued ? `#${queuePos + 1}` : pick('连讲', 'Queue')}</span>
                        </label>
                        <button
                          type="button"
                          className="card-action-btn"
                          aria-label={pick('重命名资源', 'Rename resource')}
                          title={pick('重命名', 'Rename')}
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
                          aria-label={pick('删除资源', 'Delete resource')}
                          title={pick('删除', 'Delete')}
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
                  {libraryQuery.trim()
                    ? pick('未找到匹配的教学资源。', 'No matching resources found.')
                    : pick('此处显示主动保存的教学资源。', 'Saved teaching resources will appear here.')}
                </p>
              )}
            </div>
          ) : (
            <>
              <div className="conversation" ref={conversation}>
                {isThreadLoading && (
                  <div className="conversation-skeleton" role="status" aria-label={pick('正在加载对话', 'Loading conversation')}>
                    <div className="skeleton-row user"><span className="skeleton-bar short" /></div>
                    <div className="skeleton-row assistant">
                      <span className="skeleton-bar long" />
                      <span className="skeleton-bar medium" />
                    </div>
                  </div>
                )}
                {showEmptyHero && (
                  <div className="work-hero">
                    <h1>{pick('今天准备教什么？', 'What are we teaching today?')}</h1>
                    <p>{pick('直接描述教学需求或上传材料，知芽自动规划并生成对应教学资源。', 'Describe your teaching goal or upload materials, and Zhiya will plan and build the right resource.')}</p>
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
                    <article className={m.role} key={tid + m.role + msgKey}>
                      <span className="message-avatar" aria-hidden="true">{m.role === 'user' ? pick('你', 'You') : <BrandLogo />}</span>
                      <div className="message-bubble">
                        {m.role === 'assistant' && (
                          <div className="message-meta-row">
                            <span className="message-sender">{pick('知芽助手', 'Zhiya Assistant')}</span>
                            {tid && m.message_id && (
                              <ReportAnswer thread={tid} message={m.message_id} reported={m.reported === true} />
                            )}
                            {typeof m.content === 'string' && m.content.trim() && (
                              <button
                                type="button"
                                className="message-copy-btn"
                                aria-label={pick('复制回复内容', 'Copy response')}
                                onClick={() => copyMessage(msgKey, m.content)}
                              >
                                <WorkbenchIcon
                                  path={copiedId === msgKey ? railUtilityIcons.check : railUtilityIcons.copy}
                                  size={13}
                                />
                                <span>{copiedId === msgKey ? pick('已复制', 'Copied') : pick('复制', 'Copy')}</span>
                              </button>
                            )}
                          </div>
                        )}
                        <Rich text={m.content} />
                        {m.task_proposal && <TaskProposal preview={m.task_proposal} />}
                        {chatVisualCaption(m.visual) && <p>{chatVisualCaption(m.visual)}</p>}
                        {m.media && <ChatMediaGallery media={m.media} />}
                        {failureMessages[m.failure_reason] &&
                          <p className="version-note">{failureMessages[m.failure_reason]}</p>}
                        {m.role === 'user' &&
                          m.attachment_keys?.map((_: string, j: number) => (
                            <ImagePreview key={j}
                              src={'/api/v1/conversations/' + tid + '/messages/' + m.message_id + '/images/' + j}
                              alt={pick('材料第 ' + (j + 1) + ' 页', 'Page ' + (j + 1))} />
                          ))}
                        {artifactReferences(m).map((r) => (
                          <button type="button" className="artifact-card" key={r.artifact_id}
                            aria-pressed={resource?.artifact_id === r.artifact_id &&
                              (resource?.version ?? target?.number) === (r.version ?? target?.number)}
                            onClick={() => showResource({ ...r, source: r.artifact_type === 'grading_report' ? source : undefined })}>
                            <span className="artifact-type">
                              <WorkbenchIcon path={artifactIcons[r.artifact_type] || artifactIcons.lesson_pack} />
                              {kinds[r.artifact_type] || pick('教学资源', 'Resource')}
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
                              {pick('制作讲解课件', 'Build Interactive Stage')}
                            </button>
                          )
                        )}
                      </div>
                    </article>
                  );
                })}
                {outgoing[tid] && (
                  <article className="user" aria-label={pick('正在发送的消息', 'Sending message')}>
                    <span className="message-avatar" aria-hidden="true">{pick('你', 'You')}</span>
                    <div className="message-bubble">
                      <Rich text={outgoing[tid].text} />
                      {outgoing[tid].files.map((file, i) => <FileThumbnail key={i} file={file} />)}
                      <small>{pick('正在发送', 'Sending')}</small>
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
                  <div className="starters" aria-label={pick('快捷示例', 'Quick examples')}>
                    {starters.map((s, index) => (
                      <button type="button" className="starter" key={s.title} disabled={busy}
                        onClick={() => { setDraft(s.prompt); promptInput.current?.focus(); }}>
                        <StarterIcon index={index} />
                        <div className="starter-head"><strong>{s.title}</strong><span className="starter-tag">{s.tag}</span></div>
                        <small>{s.desc}</small>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div className="composer-wrap">
                {activeSuggestions.length > 0 && !busy && (
                  <div className="suggestion-chips" aria-label={pick('快捷修订建议', 'Revision suggestions')}>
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
                  ref={composerRef}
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
                      {pick('松开以上传教学材料（JPG / PNG / WebP，最多 8 张）', 'Drop to upload materials (JPG / PNG / WebP, up to 8 files)')}
                    </div>
                  )}
                  {resource && (
                    <div className="focus-context">
                      <div className="composer-modes" role="group" aria-label={pick('发送模式', 'Composer mode')}>
                        <button type="button" aria-pressed={editing} disabled={busy} onClick={() => setEditing(true)}>
                          {pick('修订当前产物', 'Revise Artifact')}
                        </button>
                        <button type="button" aria-pressed={!editing} disabled={busy} onClick={() => { setSelection(undefined); setEditing(false); }}>
                          {pick('普通对话', 'Normal Chat')}
                        </button>
                      </div>
                      {editing && selection && <button type="button" className="material-chip" disabled={busy}
                        onClick={() => setSelection(undefined)}>
                        {pick(`只改第 ${selection.index + 1} 段`, `Edit block ${selection.index + 1}`)} ×
                      </button>}
                      <p className="composer-mode-description" aria-live="polite">
                        {editing ? (
                          <>
                            <strong>{target?.title || resource.title || pick('教学资源', 'Resource')}</strong>
                            {target?.number ? ' · v' + target.number : ''}
                            {revisionTarget
                              ? pick(' · 本条消息将作为修订要求', ' · This message will revise the artifact')
                              : pick(' · 当前版本暂不可修订', ' · Current version cannot be revised')}
                          </>
                        ) : pick('可自由提问或发起新任务。', 'Ask anything or start a new task.')}
                      </p>
                    </div>
                  )}
                  {pickedBlock && (
                    <div className="row" role="status" style={{ padding: '6px 10px', marginBottom: '6px', background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: '8px', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                      <small style={{ color: '#1d4ed8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        <strong>
                          @{pickedBlock.anchorKind === 'formula'
                            ? pick('公式', 'Formula')
                            : pickedBlock.anchorKind === 'svg'
                              ? pick('SVG标注', 'SVG')
                              : pickedBlock.anchorKind === 'stage'
                                ? pick('互动舞台', 'Stage')
                                : pickedBlock.anchorKind === 'text'
                                  ? pick('文字', 'Text')
                                  : pick('区块', 'Block')}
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
                            title={pick('切换直接修订当前课件，或仅在对话中追问', 'Switch between direct courseware revision and Q&A only')}
                          >
                            {pickedRevise ? pick('模式：修订当前课件', 'Mode: Revise Stage') : pick('模式：仅追问', 'Mode: Ask Only')}
                          </button>
                        )}
                        <button
                          type="button"
                          aria-label={pick('移除选中区块', 'Clear selected block')}
                          onClick={() => setPickedBlock(null)}
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  )}
                  {mentionOpen && (
                    <MentionMenu
                      ref={mentionRef}
                      anchorRef={composerRef}
                      current={
                        resource?.artifact_type !== 'interactive_courseware'
                          ? resource?.artifact_id
                          : undefined
                      }
                      currentTitle={resource?.title}
                      query={mentionTrigger?.query}
                      inlineSearch={choosing && !mentionTrigger}
                      close={closeMention}
                      choose={handleSelectMention}
                    />
                  )}
                  {!!selections.length && (
                    <div className="material-chips">
                      {selections.map((s, i) => (
                        <button
                          key={i}
                          type="button"
                          className="material-chip"
                          disabled={busy}
                          onClick={() => setSelections((old) => old.filter((_, j) => i !== j))}
                        >
                          <span aria-hidden="true">@</span> {s.label} ×
                        </button>
                      ))}
                    </div>
                  )}
                  <textarea
                    ref={promptInput}
                    aria-label={pick('教学任务', 'Teaching prompt')}
                    maxLength={maxPromptLength}
                    onKeyDown={(event) => {
                      if (event.nativeEvent.isComposing || event.keyCode === 229) return;
                      if (mentionOpen && mentionRef.current?.onKeyDown(event.key)) {
                        event.preventDefault();
                        return;
                      }
                      if (event.key !== 'Enter' || event.shiftKey) return;
                      event.preventDefault();
                      void send();
                    }}
                    onKeyUp={(event) => {
                      if (['ArrowUp', 'ArrowDown', 'Enter', 'Escape'].includes(event.key)) return;
                      syncMention(event.currentTarget.value, event.currentTarget.selectionStart);
                    }}
                    onClick={(event) => {
                      syncMention(event.currentTarget.value, event.currentTarget.selectionStart);
                    }}
                    value={draft}
                    disabled={busy}
                    onPaste={(e) => {
                      if (!revisionTarget && e.clipboardData.files.length) {
                        e.preventDefault();
                        add(Array.from(e.clipboardData.files));
                      }
                    }}
                    onChange={(e) => {
                      setDraft(e.target.value);
                      syncMention(e.target.value, e.target.selectionStart);
                    }}
                    placeholder={
                      revisionTarget
                        ? pick('说明要修改的位置和要求', 'Describe what to change and how')
                        : pick(
                            '说说你想做什么，输入 @ 引用已有资源，或拖拽/粘贴图片',
                            'Describe what you want to create, type @ to reference resources, or paste images',
                          )
                    }
                  />
                  {files.map((f, i) => (
                    <div key={i} className="row">
                      <FileThumbnail file={f} />
                      <small>
                        {pick(`第 ${i + 1} 页 · ${f.name}`, `Page ${i + 1} · ${f.name}`)}
                      </small>
                      <button
                        disabled={!i || busy}
                        onClick={() => {
                          const copy = [...files];
                          [copy[i], copy[i - 1]] = [copy[i - 1], copy[i]];
                          setFiles(copy);
                        }}
                      >
                        {pick('上移', 'Move up')}
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => setFiles(files.filter((_, j) => j !== i))}
                      >
                        {pick('移除', 'Remove')}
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
                      {pick('＋ 上传图片', '+ Upload Images')}
                    </button>
                    <button
                      type="button"
                      data-mention-anchor=""
                      className="composer-upload-btn"
                      disabled={busy || selections.length >= 12}
                      title={pick(
                        '引用已有课件、教案或批改（输入 @ 也可唤起）',
                        'Reference saved lessons, plans or grading (or type @)',
                      )}
                      onClick={() => {
                        if (choosing && !mentionTrigger) {
                          setChoosing(false);
                        } else {
                          setMentionTrigger(null);
                          setDismissedAt(null);
                          setChoosing(true);
                        }
                      }}
                    >
                      {pick('@ 引用', '@ Reference')}
                    </button>
                    {artifactData?.canAskStage && !files.length && !pickedBlock &&
                      resource?.artifact_type === 'interactive_courseware' && !revisionTarget && !selections.length && (
                      <button type="button" className="composer-upload-btn" disabled={busy || !draft.trim()}
                        onClick={() => void send(undefined, true)}>{pick('问问当前画面', 'Ask about this view')}</button>
                    )}
                    <button type="button" className="composer-upload-btn"
                      disabled={busy || !!revisionTarget || !!files.length || !!selections.length}
                      onClick={async () => {
                        if (tid) return setLiveThread(tid);
                        setCreating(true);
                        try {
                          const thread = await api('v1/conversations', 'POST', {title: draft.trim().slice(0, 60) || pick('实时对谈','Live conversation')});
                          active.current.id = thread.thread_id;
                          setTid(thread.thread_id);
                          syncThreadUrl(thread.thread_id, 'replace');
                          setThreads(old => [thread, ...old]);
                          setLiveThread(thread.thread_id);
                        } catch (e) { fail(e); } finally { setCreating(false); }
                      }}>{pick('实时对谈','Live call')}</button>
                    {liveThread && liveThread === tid && <LiveTalk initial={draft.slice(0,4000)}
                      thread={liveThread} dismiss={() => {
                        setLiveThread('');
                        void open(liveThread, 'none').catch(fail);
                      }} />}
                    <span className="composer-hint">
                      {draft.length > maxPromptLength * 0.75
                        ? `${draft.length} / ${maxPromptLength}`
                        : pick('Enter 发送 · Shift+Enter 换行', 'Enter to send · Shift+Enter for newline')}
                    </span>
                    <button
                      className="primary send"
                      disabled={busy || awaitingArtifact || (editing && !!resource && !revisionTarget) ||
                        (!draft.trim() && !files.length) || (!!revisionTarget && !!files.length)}
                      onClick={() => void send()}
                    >
                      {busy
                        ? progress
                        : revisionTarget
                          ? pick('提交修订', 'Submit Revision')
                          : resource
                            ? pick('发送消息', 'Send')
                            : pick('开始生成 ↗', 'Generate ↗')}
                    </button>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
        {resource && (
          <Artifact
            snapshotRef={snapshotRef}
            openDelivery={openDelivery}
            key={resource.artifact_id + ':' + (resource.version || 'active')}
            resource={resource}
            reload={artifactEpoch}
            loaded={(snapshot) => {
              if (selection && snapshot?.id === selection.id && snapshot.number !== selection.version) {
                setSelection(undefined);
                setEditing(false);
                setError(pick('版本已变更，请重新选择片段', 'Version changed. Select a block again.'));
              }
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
              sectionSet('workbench');
              setMobilePaper(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
            close={() => showResource()}
            selectVersion={(version) => showResource({ ...resource, version })}
            refresh={() => refresh().catch(fail)}
            derive={(prompt, kind, refs) => {
              if (section !== 'workbench') {
                sectionSet('workbench');
                active.current.section = 'workbench';
              }
              void send({ prompt, kind, refs });
            }}
            editRetryPrompt={(prompt) => {
              if (draft || busy || files.length) return;
              setDraft(prompt);
              sectionSet('workbench');
              setEditing(false);
              setMobilePaper(false);
              setWideArtifact(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
            editInConversation={(part) => {
              setSelection(part && {...part, id: resource.artifact_id});
              setPickedBlock(null);
              sectionSet('workbench');
              setEditing(true);
              setMobilePaper(false);
              setWideArtifact(false);
              requestAnimationFrame(() => promptInput.current?.focus());
            }}
            retryCourseware={async (prompt) => {
              if (section !== 'workbench') {
                sectionSet('workbench');
                active.current.section = 'workbench';
              }
              await send({ prompt: prompt.slice(0, 2400), kind: 'interactive_courseware', refs: [] });
            }}
          />
        )}
      </main>
    </div>
  );
}
