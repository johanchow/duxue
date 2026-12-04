import { useState, useEffect, useRef } from 'react';
import Markdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { api } from './api';
import { ProgressBanner } from './ProgressBanner';
import { ImagePreview } from './MaterialPreview';
import { verificationLabels } from './workbench';
export type Data = Record<string, any>;
export type Resource = {
  artifact_id: string;
  artifact_type: string;
  title?: string;
  source?: string;
  version?: number;
  delivery_status?: string;
  verification_status?: string;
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
export const COURSEWARE_FAILURE_MESSAGES: Record<string, string> = {
  output_length_truncated:
    '本次要求的互动功能较多，单次生成的课件代码超出长度上限，未能完整输出。',
  model_timeout: '生成服务响应超时，可能是当前任务耗时过长或服务短暂繁忙。',
  model_output_invalid: '模型未返回符合格式的课件结构，未能完成生成。',
  html_sandbox_failed:
    '互动演示在离线沙箱自检中出现异常，自动修复后仍未稳定。',
  pedagogical_review_failed:
    '独立教学审核发现演示步骤或数值与核验结论存在偏差，已拦截发布。',
  mathstage_budget_exhausted:
    '生成与自动修复已达到次数上限，未能产出稳定版本。',
  output_safety_blocked: '内容未通过安全审核，请调整描述后重试。',
  production_failed: '互动课件未能完成生成，请调整要求或重试。',
};

export function Artifact({
  resource,
  reload,
  loaded,
  selectVersion,
  editInConversation,
  editRetryPrompt,
  close,
  refresh,
  derive,
  retryCourseware,
}: {
  resource: Resource;
  reload: number;
  loaded: (snapshot?: Data) => void;
  selectVersion: (version?: number) => void;
  editInConversation: () => void;
  editRetryPrompt: (prompt: string) => void;
  close: () => void;
  refresh: () => void;
  derive: (prompt: string, kind: string, material?: File) => void;
  retryCourseware?: (prompt: string) => Promise<void> | void;
}) {
  const cw = resource.artifact_type === 'interactive_courseware',
    path =
      (cw ? 'guardian/courseware/' : 'v1/artifacts/') + resource.artifact_id;
  const [data, setData] = useState<Data>(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [reviewFilter, setReviewFilter] = useState(''),
    [rename, setRename] = useState<string>(),
    [deleting, setDeleting] = useState(false),
    [page, setPage] = useState(1),
    [epoch, setEpoch] = useState(0),
    [presentation, setPresentation] = useState(false),
    [stageHeight, setStageHeight] = useState<number | null>(null),
    [stageError, setStageError] = useState(''),
    [stageLog, setStageLog] = useState<Array<{ stage: string; message: string }>>([]),
    [dismissedRevErr, setDismissedRevErr] = useState('');
  const [printAnswers, setPrintAnswers] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const actionMenu = useRef<HTMLDetailsElement>(null);
  function closeMenu() {
    if (actionMenu.current) actionMenu.current.open = false;
  }
  const frameRef = useRef<HTMLIFrameElement>(null);
  const stageSeenAt = useRef(0);
  const stageReady = useRef(false);
  useEffect(() => {
    setStageHeight(null);
    setStageError('');
  }, [resource.artifact_id, data?.state_revision]);
  useEffect(() => {
    setStageLog([]);
  }, [resource.artifact_id]);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (!frameRef.current || e.source !== frameRef.current.contentWindow)
        return;
      const msg = e.data;
      if (!msg || typeof msg !== 'object') return;
      if (msg.type === 'mathstage:ready' || msg.type === 'mathstage:heartbeat') {
        stageReady.current = true;
        stageSeenAt.current = Date.now();
      } else if (msg.type === 'mathstage:size' && Number.isFinite(msg.height)) {
        const clamped = Math.max(480, Math.min(1200, Math.ceil(msg.height) + 24));
        setStageHeight(clamped);
      } else if (msg.type === 'mathstage:error') {
        setStageError(String(msg.message || '互动舞台运行异常'));
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);
  useEffect(() => {
    let live = true,
      timer: ReturnType<typeof setTimeout>,
      mediaEvents: EventSource | undefined;
    async function load() {
      try {
        const d = await api(path + (resource.version ? "?version=" + resource.version : ""));
        if (!live) return;
        setData(d);
        const number = cw ? d.current_version?.version_no : d.version;
        const latest = d.active_version ?? number;
        loaded({
          id: resource.artifact_id, requested: resource.version, title: d.title, number,
          courseware: cw, path, stateRevision: d.state_revision,
          editable: Boolean(number && number === latest && !d.active_revision_pending && (!cw || d.status === 'ready')),
        });
        if (['queued', 'running'].includes(d.media_status)) {
          mediaEvents = new EventSource('/api/' + path + '/media-events');
          mediaEvents.onmessage = (event) => {
            if (!live) return;
            const { status } = JSON.parse(event.data);
            if (status === 'queued' || status === 'running') {
              setData((current) => current && { ...current, media_status: status,
                media_message: status === 'running' ? '正在生成插画' : '插画已排队' });
            } else {
              mediaEvents?.close();
              void load();
            }
          };
          mediaEvents.onerror = () => {
            mediaEvents?.close();
            if (live) timer = setTimeout(load, 1500);
          };
          return;
        }
        const inFlight =
          cw &&
          ((!d.current_version && !['failed', 'ready'].includes(d.status)) ||
            d.active_revision_pending);
        if (inFlight) {
          const ps = d.production_status;
          const msg =
            ps?.message ||
            (d.active_revision_pending ? '正在修订互动课件…' : '正在准备制作互动课件…');
          const st = ps?.stage || 'queued';
          setStageLog((prev) => {
            const last = prev[prev.length - 1];
            if (last && last.stage === st && last.message === msg) return prev;
            return [...prev, { stage: st, message: msg }];
          });
          timer = setTimeout(load, 1200);
        } else if (cw && d.status === 'ready' && !d.active_revision_pending) {
          setStageLog([]);
        }
      } catch (e) {
        if (live) setError((e as Error).message);
      }
    }
    load();
    return () => {
      live = false;
      mediaEvents?.close();
      clearTimeout(timer);
    };
  }, [path, epoch, cw, resource.version, reload, loaded]);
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
        await api(path + '/' + action, 'POST', {
          ...common,
          expected_state_revision: data.state_revision,
        });
      else
        await api(path + '/commands', 'POST', {
          ...common,
          action,
          expected_revision: data.state_revision,
        });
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
    const title = remove ? '' : rename?.trim();
    if (!remove && !title) return;
    setBusy(true);
    try {
      await api(path, remove ? 'DELETE' : 'PATCH', {
        command_id: crypto.randomUUID(),
        expected_state_revision: data.state_revision,
        title,
      });
      refresh();
      if (remove) close();
      else { setRename(undefined); setEpoch((n) => n + 1); }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const source =
    resource.artifact_type === 'grading_report'
      ? data?.page_count ? '/api/' + path + '/images/' : resource.source
      : undefined;
  async function continueFrom(block: Data, course: boolean) {
    const version = data?.version ?? data?.current_version?.version_no;
    const action = course ? '制作讲解课件' : '出两道巩固变式题';
    const kind = course ? 'interactive_courseware' : 'lesson_pack';
    const reference = [data?.title, version && 'v' + version, block.page && '第 ' + block.page + ' 页', block.label].filter(Boolean).join(' · ');
    const prompt = `针对「${reference}」中的这道题${action}。
${block.stem}`.slice(0, 2400);
    if (!source || !block.page) {
      derive(prompt, kind);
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
        kind,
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
  const curVer = data?.current_version,
    htmlStage = curVer?.rendered_html || curVer?.html_document || '',
    hasCourseware = Boolean(htmlStage),
    controls = cw ? data?.history_controls : data;
  const version = curVer?.version_no ?? data?.version;
  const historical = !!resource.version && data?.active_version !== undefined && version !== data.active_version;
  const gradingItems: Data[] = data?.blocks?.filter((block: Data) => block.kind === 'grading_item') || [];
  const verification = curVer?.verification_status ?? data?.verification_status;
  const versions: number[] = cw
    ? (controls?.version_summaries || []).map((item: Data) => item.version_no)
    : controls?.versions || [];
  const saved = data?.saved || data?.retention_status === 'saved';
  const paperDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (deleting && !paperDialog.current?.open) paperDialog.current?.showModal();
  }, [deleting]);
  useEffect(() => {
    if (!cw || !htmlStage || stageError) return;
    stageReady.current = false;
    stageSeenAt.current = Date.now();
    const check = () => {
      if (document.hidden) {
        stageSeenAt.current = Date.now();
        return;
      }
      const limit = stageReady.current ? 7000 : 10000;
      if (Date.now() - stageSeenAt.current > limit) {
        setStageError(stageReady.current ? '互动舞台失去响应' : '互动舞台启动超时');
      }
    };
    const resume = () => { stageSeenAt.current = Date.now(); };
    const timer = setInterval(check, 1000);
    document.addEventListener('visibilitychange', resume);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', resume);
    };
  }, [cw, htmlStage, resource.artifact_id, data?.state_revision, stageError]);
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
        <div className="paper-heading">
          <div className="paper-identity">
            <small>{cw ? '互动课件' : resource.artifact_type === 'grading_report' ? '批改诊断' :
              resource.artifact_type === 'creative_work' ? '图解与创作' : '教案与练习'}</small>
            <h2>{data?.title || resource.title || '教学资源'}</h2>
            <div className="paper-meta">
              {version && <span>v{version}</span>}
              {verificationLabels[verification] && (
                <span className="status-badge" data-status={verification}>{verificationLabels[verification]}</span>
              )}
            </div>
          </div>
          <div className="paper-actions">
            {cw && hasCourseware && (
              <button onClick={() => {
                if (presentation) {
                  setPresentation(false);
                  if (document.fullscreenElement) void document.exitFullscreen();
                } else {
                  setPresentation(true);
                  panel.current?.requestFullscreen?.().catch(() => {});
                }
              }}>
                {presentation ? '退出授课' : '全屏授课'}
              </button>
            )}
            {!presentation && data && (
              <details className="paper-menu" ref={actionMenu}
                onBlur={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') {
                    event.currentTarget.open = false;
                    event.currentTarget.querySelector('summary')?.focus();
                  }
                }}>
                <summary aria-label="更多产物操作" title="更多产物操作"><span aria-hidden="true">•••</span></summary>
                <div className="paper-menu-items">
                  {(versions.length > 1 || historical) && (
                    <label className="paper-version-select">
                      查看版本
                      <select aria-label="产物版本" value={resource.version || ''} onChange={(event) => {
                        closeMenu();
                        selectVersion(event.target.value ? Number(event.target.value) : undefined);
                      }}>
                        <option value="">当前版本</option>
                        {[...new Set([...versions, ...(resource.version ? [resource.version] : [])])].map((number) =>
                          <option key={number} value={number}>v{number}</option>)}
                      </select>
                    </label>
                  )}
                  {!historical && (!cw || hasCourseware) && (
                    <>
                      <button disabled={busy || saved} onClick={() => { closeMenu(); void command('save'); }}>
                        {saved ? '已保存' : '保存到资源库'}
                      </button>
                      <button disabled={busy || data.active_revision_pending} onClick={() => { closeMenu(); editInConversation(); }}>
                        在对话中修订
                      </button>
                      {['undo', 'redo'].map((action, i) => (
                        <button key={action} disabled={busy || !controls?.['can_' + action]}
                          onClick={() => { closeMenu(); void command(action); }}>
                          {i ? '重做' : '撤销'}
                        </button>
                      ))}
                      {saved && <>
                        <button disabled={busy} onClick={() => { closeMenu(); setRename(data.title); }}>重命名</button>
                        <button disabled={busy} onClick={() => { closeMenu(); setDeleting(true); }}>删除资源</button>
                      </>}
                    </>
                  )}
                  {resource.artifact_type === 'lesson_pack' && (
                    <label className="paper-print-answers">
                      <input type="checkbox" checked={printAnswers} onChange={(e) => setPrintAnswers(e.target.checked)} />
                      打印参考答案
                    </label>
                  )}
                  <button onClick={() => { closeMenu(); window.print(); }}>打印 / PDF</button>
                  {!cw && !historical && ['pdf', 'docx', 'pptx', 'png'].map((format) => (
                    <a key={format} href={`/api/v1/artifacts/${resource.artifact_id}/export?format=${format}`}
                      download onClick={closeMenu}>导出 {format.toUpperCase()}</a>
                  ))}
                </div>
              </details>
            )}
            {!presentation && (
              <button className="paper-close" aria-label="关闭资源" title="关闭资源" onClick={close}>×</button>
            )}
          </div>
        </div>
        {rename !== undefined && (
          <form className="tools" onSubmit={(event) => {
            event.preventDefault();
            void libraryChange(false);
          }}>
            <input aria-label="资源名称" maxLength={80} value={rename} onChange={(event) => setRename(event.target.value)} />
            <button disabled={busy || !rename.trim()}>确认名称</button>
            <button type="button" onClick={() => setRename(undefined)}>取消</button>
          </form>
        )}
        <dialog ref={paperDialog} onClose={() => setDeleting(false)} aria-label="删除资源">
          <p>删除「{data?.title}」及其历史版本？</p>
          <div className="tools">
            <button onClick={() => paperDialog.current?.close()}>取消</button>
            <button disabled={busy} onClick={() => void libraryChange(true)}>确认删除</button>
          </div>
        </dialog>
      </div>
      {error && (
        <p role="alert">
          {error}{' '}
          <button onClick={() => { setError(''); setEpoch((n) => n + 1); }}>重新读取</button>
        </p>
      )}
      {!data && !error && <p>正在打开…</p>}
      {data && (
        <>
          {(curVer?.change_summary || data.change_summary) &&
            <p className="version-note">{curVer?.change_summary || data.change_summary}</p>}
          {cw &&
            stageLog.length > 0 &&
            (data.active_revision_pending ||
              (!hasCourseware && data.status !== 'failed')) && (
              <ProgressBanner
                current={stageLog[stageLog.length - 1].message}
                recent={stageLog.slice(0, -1).map((e) => e.message)}
              />
            )}
          {cw ? (
            hasCourseware ? (
              <div className="mathstage-wrap">
                {!data.active_revision_pending &&
                  data.production_status?.stage === 'failed' &&
                  dismissedRevErr !== (data.production_status?.updated_at || 'failed') && (
                    <div className="courseware-revision-failed" role="alert">
                      <span>
                        {data.production_status?.message ||
                          `本次修改未完成，已保留当前第 v${curVer?.version_no ?? 1} 版。`}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setDismissedRevErr(
                            data.production_status?.updated_at || 'failed',
                          )
                        }
                      >
                        知道了
                      </button>
                    </div>
                  )}
                {curVer?.methodology_key && !presentation && (
                  <p className="mathstage-meta">
                    核心思路：{curVer.methodology_key}
                  </p>
                )}
                {stageError ? (
                  <figure className="mathstage-fallback">
                    {curVer?.fallback_screenshot && (
                      <img
                        src={curVer.fallback_screenshot}
                        alt={data.title || '互动课件静态预览'}
                        style={{ maxWidth: '100%' }}
                      />
                    )}
                    <figcaption>
                      互动舞台运行时已安全降级：{stageError}
                      {curVer?.fallback_summary ? `（${curVer.fallback_summary}）` : ''}
                    </figcaption>
                    <button onClick={() => setStageError('')}>重新加载互动舞台</button>
                  </figure>
                ) : (
                  <iframe
                    ref={frameRef}
                    key={
                      resource.artifact_id +
                      '-v' +
                      (curVer?.version_no ?? 0) +
                      '-r' +
                      data.state_revision
                    }
                    className="mathstage-frame"
                    style={
                      !presentation && stageHeight
                        ? { height: stageHeight + 'px' }
                        : undefined
                    }
                    title={data.title || resource.title || '互动课件'}
                    sandbox="allow-scripts"
                    srcDoc={htmlStage}
                  />
                )}
              </div>
            ) : data.status === 'failed' ? (
              <div className="courseware-failed" role="alert">
                <strong>互动课件未能完成生成</strong>
                <p>
                  {COURSEWARE_FAILURE_MESSAGES[data.failure_reason] ||
                    data.production_status?.message ||
                    COURSEWARE_FAILURE_MESSAGES.production_failed}
                </p>
                {(() => {
                  const basePrompt = String(
                    data.prompt_text || data.title || '制作互动教学课件',
                  ).trim();
                  const preferCompact =
                    data.failure_reason === 'output_length_truncated' ||
                    data.failure_reason === 'mathstage_budget_exhausted';
                  const compactPrompt =
                    basePrompt +
                    '（精简版要求：聚焦1个典型例题，采用简洁数据驱动实现，保留核心分步演播与上一步/下一步/重播控制，去掉次要装饰样式与复杂动效）';
                  return (
                    <div className="courseware-failed-actions">
                      {retryCourseware && (
                        <button
                          type="button"
                          className="primary"
                          disabled={busy}
                          onClick={() => {
                            setBusy(true);
                            Promise.resolve(
                              retryCourseware(preferCompact ? compactPrompt : basePrompt),
                            )
                              .catch((e) => setError(String(e)))
                              .finally(() => setBusy(false));
                          }}
                        >
                          {preferCompact ? '精简版重试' : '原样重试'}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => editRetryPrompt(basePrompt)}
                      >
                        修改要求
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          derive(
                            '请先生成一份可直接授课的分步板书与文字讲义：' + basePrompt,
                            'lesson_pack',
                          )
                        }
                      >
                        先生成文字讲义
                      </button>
                    </div>
                  );
                })()}
                {data.degraded_text && (
                  <details className="mathstage-meta">
                    <summary>查看题目核验结论（可直接参考）</summary>
                    <p>{data.degraded_text}</p>
                  </details>
                )}
              </div>
            ) : null
          ) : (
            <div className={source ? 'review' : ''}>
              {source && (
                <figure>
                  <ImagePreview src={source + (page - 1)} alt={'作业原页 ' + page} />
                  <figcaption>
                    <select aria-label="原卷页码" value={page} onChange={(event) => setPage(Number(event.target.value))}>
                      {Array.from({ length: data.page_count || Math.max(1, ...gradingItems.map((item) => item.page || 1)) }, (_, i) =>
                        <option key={i} value={i + 1}>第 {i + 1} 页</option>)}
                    </select>
                  </figcaption>
                </figure>
              )}
              <div>
                {gradingItems.length > 0 && (
                  <div className="review-summary" aria-label="批改统计">
                    {[['', '全部'], ['correct', '正确'], ['incorrect', '需订正'], ['needs_manual_review', '待人工复核']].map(([status, label]) => (
                      <button key={status} type="button" data-status={status} aria-pressed={reviewFilter === status}
                        onClick={() => setReviewFilter(status)}>
                        {label} {status ? gradingItems.filter((item) => item.status === status).length : gradingItems.length}
                      </button>
                    ))}
                  </div>
                )}
                {data.blocks?.map((b: Data, i: number) => (
                  <article key={b.block_id || i} className={reviewFilter && b.status !== reviewFilter ? 'filtered-question' : undefined}>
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
                    {b.heading && <h3>{b.heading}</h3>}
                    {b.kind === 'diagram' && b.source && (
                      <figure className="creative-diagram">
                        {(b.format || 'svg') === 'svg' ? (
                          <img
                            src={
                              'data:image/svg+xml;charset=utf-8,' +
                              encodeURIComponent(String(b.source))
                            }
                            alt={b.title || b.caption || '结构图'}
                            style={{ maxWidth: '100%', height: 'auto', display: 'block', margin: '0 auto' }}
                          />
                        ) : (
                          <pre>{String(b.source)}</pre>
                        )}
                        {(b.caption || b.title) && (
                          <figcaption>{b.caption || b.title}</figcaption>
                        )}
                      </figure>
                    )}
                    {(b.kind === 'illustration' || b.kind === 'photo') && (
                      <figure className="creative-diagram">
                        {b.data_url ? (
                          <img
                            src={String(b.data_url)}
                            alt={b.caption || '配图'}
                            style={{ maxWidth: '100%', height: 'auto' }}
                          />
                        ) : (
                          <p>{b.kind === 'photo' ? '照片暂不可用' : data?.media_message || b.note || '图片素材待生成'}</p>
                        )}
                        {b.caption && <figcaption>{b.caption}</figcaption>}
                        {b.kind === 'photo' && b.source_url && (
                          <small>来源　<a href={b.source_url} target="_blank" rel="noreferrer">{b.source_title}</a></small>
                        )}
                      </figure>
                    )}
                    <Rich text={b.stem || b.text} />
                    {b.student_answer && <p>学生作答　{b.student_answer}</p>}
                    {verificationLabels[b.status] && (
                      <span className="status-badge" data-status={b.status}>{verificationLabels[b.status]}</span>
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
          {cw && hasCourseware && (
            <div className="printonly">
              <article>
                <h3>{data.title || resource.title || '互动课件'}</h3>
                {curVer?.methodology_key && <p>{curVer.methodology_key}</p>}
                {curVer?.fallback_screenshot && (
                  <img
                    src={curVer.fallback_screenshot}
                    alt={data.title || '互动课件预览'}
                    style={{ maxWidth: '100%' }}
                  />
                )}
                {curVer?.fallback_summary && (
                  <Rich text={curVer.fallback_summary} />
                )}
              </article>
            </div>
          )}
        </>
      )}
    </section>
  );
}
