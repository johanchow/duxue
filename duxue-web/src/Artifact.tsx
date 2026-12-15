import { MaterialPicker } from './features/chat/MaterialPicker';
import type { Data, Resource } from './api/resources';
import { useArtifactWorkbench } from './features/artifact/hooks/useArtifactWorkbench';
import { BlockRenderer } from './renderers/blocks/BlockRenderer';
import { type ArtifactBlock } from './api/artifact-block';
import { MathStageHost } from './renderers/MathStageHost';
import type { StageSelection } from './api/mathstage';
import { useState, useEffect, useRef } from 'react';
import { Rich } from './renderers/Rich';
export { Rich } from './renderers/Rich';
import { api } from './api';
import { useI18n } from './i18n';
import { ProgressBanner } from './ProgressBanner';
import { ImagePreview } from './MaterialPreview';
import {
  getArtifactLabels,
  getCoursewareFailureMessages,
  getVerificationLabels,
} from './workbench';
export { COURSEWARE_FAILURE_MESSAGES } from "./workbench";

function toPhotoDataUrl(raw: string): string {
  const value = raw.trim();
  if (!value) return '';
  if (value.startsWith('data:')) return value;
  const mime = value.startsWith('/9j/')
    ? 'image/jpeg'
    : value.startsWith('UklGR')
      ? 'image/webp'
      : value.startsWith('R0lGOD')
        ? 'image/gif'
        : 'image/png';
  return `data:${mime};base64,${value}`;
}

function formatAnswerLine(answer: string, index: number, total: number): string {
  const trimmed = answer.trim();
  if (total <= 1) return trimmed;
  if (/^(?:[（(]\s*\d+\s*[)）]|\d+\s*[.、:：)])/.test(trimmed)) return trimmed;
  return `(${index + 1}) ${trimmed}`;
}

function buildPrintDocumentTitle(title: string, version: number | undefined, artifactId: string): string {
  const cleanTitle = (title || '教学资源')
    .replace(/[\\/:*?"<>|\r\n]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 60);
  const shortId = artifactId.replace(/-/g, '').slice(0, 8);
  return [cleanTitle || '教学资源', version ? `v${version}` : '', shortId]
    .filter(Boolean)
    .join('-');
}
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
  onPickBlock,
}: {
  resource: Resource;
  reload: number;
  loaded: (snapshot?: Data) => void;
  selectVersion: (version?: number) => void;
  editInConversation: () => void;
  editRetryPrompt: (prompt: string) => void;
  close: () => void;
  refresh: () => void;
  derive: (prompt: string, kind: string, refs: Data[]) => void;
  retryCourseware?: (prompt: string) => Promise<void> | void;
  onPickBlock?: (selection: StageSelection) => void;
}) {
  const { locale, pick } = useI18n();
  const verificationLabels = getVerificationLabels(locale);
  const artifactLabels = getArtifactLabels(locale);
  const failureMessages = getCoursewareFailureMessages(locale);
  const {cw, path, data, error, setError, setEpoch, stageLog} =
    useArtifactWorkbench(resource, reload, loaded);
  const [busy, setBusy] = useState(false),
    [reviewFilter, setReviewFilter] = useState(''),
    [rename, setRename] = useState<string>(),
    [deleting, setDeleting] = useState(false),
    [page, setPage] = useState(1),
    [presentation, setPresentation] = useState(false),
    [dismissedRevErr, setDismissedRevErr] = useState(''),
    [pickerActive, setPickerActive] = useState(false),
    [acceptedVersion, setAcceptedVersion] = useState<number | null>(null),
    [showDiffOverlay, setShowDiffOverlay] = useState(true),
    [holdingCssCompare, setHoldingCssCompare] = useState(false);
  const [printAnswers, setPrintAnswers] = useState(false);
  const [sourcePhotos, setSourcePhotos] = useState<string[]>([]);
  const panel = useRef<HTMLDivElement>(null);
  const actionMenu = useRef<HTMLDetailsElement>(null);
  function closeMenu() {
    if (actionMenu.current) actionMenu.current.open = false;
  }
  useEffect(() => {
    const update = () => setPresentation(!!document.fullscreenElement);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  useEffect(() => {
    setAcceptedVersion(null);
  }, [resource.artifact_id]);
  useEffect(() => {
    if (!pickerActive) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPickerActive(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [pickerActive]);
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
      if (action === 'accept') setAcceptedVersion(null);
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
  const [sourceRef, setSourceRef] = useState<Data>();
  async function continueFrom(block: Data, course: boolean) {
    if (!data?.version) return;
    setBusy(true);
    try {
      const options = await api('v1/agent/materials/' + resource.artifact_id + '?version=' + data.version);
      const index = data.blocks.indexOf(block);
      const part = options.parts.find((p: Data) => p.index === index);
      if (!part) throw new Error(pick('材料片段不可用', 'Selection unavailable'));
      const refs = [part.ref];
      if (source && block.page) {
        const image = options.images.find((img: Data) => img.page === block.page);
        if (!image) throw new Error(pick('原图不可用', 'Source image unavailable'));
        refs.push(image.ref);
      }
      derive(course ? '根据选中材料制作讲解课件' : '根据选中材料出两道巩固变式题',
        course ? 'interactive_courseware' : 'lesson_pack', refs);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const curVer = data?.current_version,
    htmlStage = curVer?.rendered_html || curVer?.html_document || '',
    deliveryGrade: string = curVer?.delivery_grade || 'verified',
    reviewNotes: string[] = Array.isArray(curVer?.review_notes) ? curVer.review_notes : [],
    hasStaticFallback = Boolean(curVer?.fallback_summary || (curVer?.steps && curVer.steps.length > 0)),
    hasCourseware = Boolean(htmlStage) || (deliveryGrade === 'fallback_only' && hasStaticFallback),
    controls = cw ? data?.history_controls : data;
  const version = curVer?.version_no ?? data?.version;
  const historical = !!resource.version && data?.active_version !== undefined && version !== data.active_version;
  const gradingItems: Data[] = data?.blocks?.filter((block: Data) => block.kind === 'grading_item') || [];
  const verification = curVer?.verification_status ?? data?.verification_status;
  const persistedAccepted = typeof data?.accepted_version === 'number' ? data.accepted_version : null;
  const isVersionAccepted = Boolean(
    version && (acceptedVersion === version || persistedAccepted === version),
  );
  const effectiveVerification =
    cw &&
    isVersionAccepted &&
    ['low_confidence', 'needs_manual_review', 'partial_needs_review'].includes(verification)
      ? 'human_confirmed'
      : verification;
  const versions: number[] = cw
    ? (controls?.version_summaries || []).map((item: Data) => item.version_no)
    : controls?.versions || [];
  const saved = data?.saved || data?.retention_status === 'saved';
  const photoCount = typeof data?.photo_count === 'number' ? data.photo_count : 0;
  useEffect(() => {
    setSourcePhotos([]);
    if (!cw || !hasCourseware || (!saved && photoCount <= 0)) return;
    let alive = true;
    api(path + '/photos')
      .then((res) => {
        if (!alive) return;
        const list = Array.isArray(res?.photos)
          ? res.photos
              .filter((item: unknown): item is string => typeof item === 'string' && Boolean(item.trim()))
              .map(toPhotoDataUrl)
          : [];
        setSourcePhotos(list);
      })
      .catch(() => {
        if (alive) setSourcePhotos([]);
      });
    return () => {
      alive = false;
    };
  }, [cw, hasCourseware, path, photoCount, saved]);
  const paperDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (deleting && !paperDialog.current?.open) paperDialog.current?.showModal();
  }, [deleting]);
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
            <small>{artifactLabels[resource.artifact_type] || pick('教学资源', 'Resource')}</small>
            <h2>{data?.title || resource.title || pick('教学资源', 'Resource')}</h2>
            <div className="paper-meta">
              {version && <span>v{version}</span>}
              {data?.material_refs?.map((ref: Data, i: number) =>
                <button key={i} type="button" onClick={() => setSourceRef(ref)}>{pick('来源', 'Source')} {i+1}</button>)}
              {sourceRef && <MaterialPicker source={sourceRef} close={() => setSourceRef(undefined)}/>}
              {verificationLabels[effectiveVerification] && (
                <span className="status-badge" data-status={effectiveVerification}>{verificationLabels[effectiveVerification]}</span>
              )}
              {deliveryGrade !== 'verified' && (
                <span className="status-badge" data-status={deliveryGrade}>
                  {deliveryGrade === 'fallback_only'
                    ? pick('静态降级草稿', 'Static Fallback')
                    : pick('草稿 · 待核对', 'Draft · Needs Review')}
                </span>
              )}
            </div>
          </div>
          <div className="paper-actions">
            {cw && hasCourseware && !presentation && !historical && onPickBlock && (
              <button
                type="button"
                aria-pressed={pickerActive}
                disabled={busy || data?.active_revision_pending}
                onClick={() => setPickerActive((on) => !on)}
                title={pick('点击课件中的任意区块加入对话追问或局部修改', 'Click any element in the stage to ask or revise')}
              >
                {pickerActive ? pick('取消点选 (Esc)', 'Cancel Pick (Esc)') : pick('点选提问', 'Pick & Ask')}
              </button>
            )}
            {cw && hasCourseware && (
              <button className="primary" onClick={() => {
                if (presentation) {
                  setPresentation(false);
                  if (document.fullscreenElement) void document.exitFullscreen();
                } else {
                  setPresentation(true);
                  panel.current?.requestFullscreen?.().catch(() => {});
                }
              }}>
                <svg aria-hidden="true" viewBox="0 0 24 24" width="14" height="14" fill="currentColor">
                  {presentation ? (
                    <path d="M6 6h12v12H6z" />
                  ) : (
                    <path d="M8 5v14l11-7z" />
                  )}
                </svg>
                {presentation ? pick('退出授课', 'Exit Fullscreen') : pick('全屏授课', 'Present')}
              </button>
            )}
            {!presentation && data && !historical && (!cw || hasCourseware) && (
              <button
                type="button"
                className={saved ? 'paper-saved-btn' : 'paper-save-btn'}
                disabled={busy || saved}
                onClick={() => void command('save')}
              >
                {saved ? pick('已保存', 'Saved') : pick('保存到资源库', 'Save to Library')}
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
                <summary aria-label={pick('更多产物操作', 'More actions')} title={pick('更多产物操作', 'More actions')}><span aria-hidden="true">•••</span></summary>
                <div className="paper-menu-items">
                  {(versions.length > 1 || historical) && (
                    <label className="paper-version-select">
                      {pick('查看版本', 'Version')}
                      <select aria-label={pick('产物版本', 'Artifact version')} value={resource.version || ''} onChange={(event) => {
                        closeMenu();
                        selectVersion(event.target.value ? Number(event.target.value) : undefined);
                      }}>
                        <option value="">{pick('当前版本', 'Latest')}</option>
                        {[...new Set([...versions, ...(resource.version ? [resource.version] : [])])].map((number) =>
                          <option key={number} value={number}>v{number}</option>)}
                      </select>
                    </label>
                  )}
                  {!historical && (!cw || hasCourseware) && (
                    <>
                      <button disabled={busy || data.active_revision_pending} onClick={() => { closeMenu(); editInConversation(); }}>
                        {pick('在对话中修订', 'Revise in Chat')}
                      </button>
                      {['undo', 'redo'].map((action, i) => (
                        <button key={action} disabled={busy || !controls?.['can_' + action]}
                          onClick={() => { closeMenu(); void command(action); }}>
                          {i ? pick('重做', 'Redo') : pick('撤销', 'Undo')}
                        </button>
                      ))}
                      {saved && <>
                        <button disabled={busy} onClick={() => { closeMenu(); setRename(data.title); }}>{pick('重命名', 'Rename')}</button>
                        <button disabled={busy} onClick={() => { closeMenu(); setDeleting(true); }}>{pick('删除资源', 'Delete')}</button>
                      </>}
                    </>
                  )}
                  {resource.artifact_type === 'lesson_pack' && (
                    <label className="paper-print-answers">
                      <input type="checkbox" checked={printAnswers} onChange={(e) => setPrintAnswers(e.target.checked)} />
                      {pick('打印参考答案', 'Include Answer Key')}
                    </label>
                  )}
                  <button
                    onClick={() => {
                      closeMenu();
                      const prevTitle = document.title;
                      document.title = buildPrintDocumentTitle(
                        data.title || resource.title || pick('教学资源', 'Resource'),
                        version,
                        resource.artifact_id,
                      );
                      const restore = () => {
                        document.title = prevTitle;
                        window.removeEventListener('afterprint', restore);
                      };
                      window.addEventListener('afterprint', restore, { once: true });
                      window.print();
                      setTimeout(restore, 1000);
                    }}
                  >
                    {pick('打印 / PDF', 'Print / PDF')}
                  </button>
                  {!cw && !historical && ['pdf', 'docx', 'pptx', 'png'].map((format) => (
                    <a key={format} href={`/api/v1/artifacts/${resource.artifact_id}/export?format=${format}`}
                      download onClick={closeMenu}>{pick('导出 ', 'Export ')}{format.toUpperCase()}</a>
                  ))}
                </div>
              </details>
            )}
            {!presentation && (
              <button className="paper-close" aria-label={pick('关闭资源', 'Close')} title={pick('关闭资源', 'Close')} onClick={close}>×</button>
            )}
          </div>
        </div>
        {rename !== undefined && (
          <form className="tools" onSubmit={(event) => {
            event.preventDefault();
            void libraryChange(false);
          }}>
            <input aria-label={pick('资源名称', 'Resource name')} maxLength={80} value={rename} onChange={(event) => setRename(event.target.value)} />
            <button disabled={busy || !rename.trim()}>{pick('确认名称', 'Save')}</button>
            <button type="button" onClick={() => setRename(undefined)}>{pick('取消', 'Cancel')}</button>
          </form>
        )}
        <dialog ref={paperDialog} onClose={() => setDeleting(false)} aria-label={pick('删除资源', 'Delete resource')}>
          <p>{pick(`删除「${data?.title}」及其历史版本？`, `Delete "${data?.title}" and its version history?`)}</p>
          <div className="tools">
            <button onClick={() => paperDialog.current?.close()}>{pick('取消', 'Cancel')}</button>
            <button disabled={busy} onClick={() => void libraryChange(true)}>{pick('确认删除', 'Delete')}</button>
          </div>
        </dialog>
      </div>
      {error && (
        <p role="alert">
          {error}{' '}
          <button onClick={() => { setError(''); setEpoch((n) => n + 1); }}>{pick('重新读取', 'Retry')}</button>
        </p>
      )}
      {!data && !error && (
        <div className="paper-skeleton" role="status" aria-label={pick('正在打开教学资源', 'Loading resource')}>
          <span className="skeleton-bar medium" />
          <span className="skeleton-bar long" />
          <span className="skeleton-bar long" />
          <span className="skeleton-bar short" />
        </div>
      )}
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
                {!presentation && deliveryGrade !== 'verified' && (
                  <div className="courseware-revision-failed" role="status">
                    <span>
                      {deliveryGrade === 'fallback_only' ? '已降级为静态步骤草稿：' : '草稿待核对：'}
                      {reviewNotes.length > 0
                        ? reviewNotes.join('；')
                        : '存在未通过的自动审校提示，可直接预览或继续对话修订。'}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        editRetryPrompt(
                          '请按以下审校提示继续修复当前课件：' +
                            (reviewNotes.join('；') || '修复互动演示并重新校验'),
                        )
                      }
                    >
                      按提示继续修复
                    </button>
                  </div>
                )}
                {curVer?.methodology_key && !presentation && (
                  <p className="mathstage-meta">
                    核心思路：{curVer.methodology_key}
                  </p>
                )}
                {pickerActive && (
                  <div className="courseware-revision-failed" role="status">
                    <span>点选模式已开启：请在下方课件中点击任意公式、步骤或图表区块加入对话（按 Esc 取消）。</span>
                    <button type="button" onClick={() => setPickerActive(false)}>取消</button>
                  </div>
                )}
                {(() => {
                  const parentVersion: number | null =
                    typeof curVer?.parent_version_no === 'number'
                      ? curVer.parent_version_no
                      : version && version > 1
                        ? version - 1
                        : null;
                  const locDiff = curVer?.localized_diff || null;
                  const touchedCount = Array.isArray(locDiff?.touched_blocks)
                    ? locDiff.touched_blocks.length
                    : 0;
                  const totalBlocks =
                    typeof locDiff?.total_blocks === 'number'
                      ? locDiff.total_blocks
                      : 0;
                  const untouchedCount =
                    totalBlocks > touchedCount ? totalBlocks - touchedCount : 0;
                  if (
                    presentation ||
                    data.active_revision_pending ||
                    !version ||
                    version < 2 ||
                    !controls?.can_undo ||
                    isVersionAccepted
                  ) {
                    return null;
                  }
                  return (
                    <div className="courseware-revision-failed" role="status">
                      <span>
                        已修订至 v{version}
                        {curVer?.change_summary ? `：${curVer.change_summary}` : ''}
                        {touchedCount > 0 && untouchedCount > 0
                          ? `（仅修改 ${touchedCount} 个区域，其余 ${untouchedCount} 个区域未改动）`
                          : ''}
                      </span>
                      <div className="tools" style={{ gap: '6px' }}>
                        {!historical && locDiff && locDiff.op === 'update_css' && (
                          <button
                            type="button"
                            disabled={busy}
                            onPointerDown={() => setHoldingCssCompare(true)}
                            onPointerUp={() => setHoldingCssCompare(false)}
                            onPointerLeave={() => setHoldingCssCompare(false)}
                            onPointerCancel={() => setHoldingCssCompare(false)}
                          >
                            {holdingCssCompare ? '正在预览原样式' : '按住对比原样式'}
                          </button>
                        )}
                        {!historical && locDiff && locDiff.op !== 'update_css' && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => setShowDiffOverlay((on) => !on)}
                          >
                            {showDiffOverlay ? '查看最终效果' : '显示修订对比'}
                          </button>
                        )}
                        {parentVersion !== null && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              selectVersion(historical ? undefined : parentVersion)
                            }
                          >
                            {historical
                              ? `回到新版 v${data?.active_version ?? version}`
                              : `对比上一版 v${parentVersion}`}
                          </button>
                        )}
                        {!historical && (
                          <>
                            <button
                              type="button"
                              className="primary"
                              disabled={busy}
                              onClick={() => {
                                setAcceptedVersion(version);
                                setShowDiffOverlay(false);
                                void command('accept');
                              }}
                            >
                              接受修改
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setAcceptedVersion(null);
                                void command('undo');
                              }}
                            >
                              {parentVersion !== null
                                ? `撤销回到 v${parentVersion}`
                                : '退回上一版'}
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })()}
                {htmlStage ? (
                  <MathStageHost key={resource.artifact_id + '/' + curVer?.version_no + '/' + data.state_revision}
                    htmlStage={htmlStage} title={data.title || resource.title || '互动课件'}
                    screenshot={curVer?.fallback_screenshot} summary={curVer?.fallback_summary}
                    presentation={presentation}
                    pickerActive={pickerActive}
                    holdCompareCss={holdingCssCompare}
                    diffOverlay={
                      !presentation &&
                      !historical &&
                      version &&
                      version >= 2 &&
                      !isVersionAccepted &&
                      curVer?.localized_diff
                        ? { active: showDiffOverlay, diff: curVer.localized_diff }
                        : undefined
                    }
                    onSelectBlock={(sel) => {
                      setPickerActive(false);
                      onPickBlock?.(sel);
                    }} />
                ) : (
                  <div className="courseware-static-fallback">
                    {curVer?.fallback_summary && <Rich text={curVer.fallback_summary} />}
                  </div>
                )}
              </div>
            ) : data.status === 'failed' ? (
              <div className="courseware-failed" role="alert">
                <strong>互动课件未能完成生成</strong>
                <p>
                  {failureMessages[data.failure_reason] ||
                    data.production_status?.message ||
                    failureMessages.production_failed}
                </p>
                {(() => {
                  const basePrompt = String(
                    data.prompt_text || data.title || '制作互动教学课件',
                  ).trim();
                  const missingContext =
                    data.failure_reason === 'problem_context_missing';
                  const preferCompact =
                    data.failure_reason === 'output_length_truncated' ||
                    data.failure_reason === 'mathstage_budget_exhausted';
                  const compactPrompt =
                    basePrompt +
                    '（精简版要求：聚焦1个典型例题，采用简洁数据驱动实现，保留核心分步演播与上一步/下一步/重播控制，去掉次要装饰样式与复杂动效）';
                  return (
                    <div className="courseware-failed-actions">
                      {retryCourseware && !missingContext && (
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
                        className={missingContext ? 'primary' : undefined}
                        disabled={busy}
                        onClick={() => editRetryPrompt(basePrompt)}
                      >
                        {missingContext ? '补充题目重试' : '修改要求'}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          derive(
                            '请先生成一份可直接授课的分步板书与文字讲义：' + basePrompt,
                            'lesson_pack', [],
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
                  <div className="review-summary" aria-label={pick('批改统计', 'Grading summary')}>
                    {([
                      ['', pick('全部', 'All')],
                      ['correct', verificationLabels.correct],
                      ['partial', verificationLabels.partial],
                      ['incorrect', verificationLabels.incorrect],
                      ['needs_manual_review', verificationLabels.needs_manual_review],
                    ] as const).map(([status, label]) => (
                      <button key={status} type="button" data-status={status} aria-pressed={reviewFilter === status}
                        onClick={() => setReviewFilter(status)}>
                        {label} {status ? gradingItems.filter((item) => item.status === status).length : gradingItems.length}
                      </button>
                    ))}
                  </div>
                )}
                {data.blocks?.map((block: ArtifactBlock, i: number) => (
                  <BlockRenderer key={block.block_id || i} block={block} mediaMessage={data.media_message}
                    busy={busy} reviewFilter={reviewFilter} setPage={setPage} continueFrom={continueFrom}/>
                ))}
              </div>
            </div>
          )}
          {cw && hasCourseware && (
            <div className="printonly courseware-print">
              <article>
                <header className="courseware-print-header">
                  <div className="courseware-print-kicker">知芽 · 互动课件讲义</div>
                  <h3>{data.title || resource.title || '互动课件'}</h3>
                  <div className="courseware-print-pills">
                    {version && <span className="print-pill">v{version}</span>}
                    {data.verification_summary?.subject &&
                      data.verification_summary.subject !== 'general' && (
                        <span className="print-pill">{data.verification_summary.subject}</span>
                      )}
                    {verificationLabels[effectiveVerification] && (
                      <span className="print-pill status" data-status={effectiveVerification}>
                        {verificationLabels[effectiveVerification]}
                      </span>
                    )}
                  </div>
                </header>
                {(data.verification_summary?.stem_text || data.prompt_text || sourcePhotos.length > 0) && (
                  <section className="print-card print-stem-card">
                    <h4 className="print-card-title">原题</h4>
                    {(data.verification_summary?.stem_text || data.prompt_text) && (
                      <Rich text={data.verification_summary?.stem_text || data.prompt_text} />
                    )}
                    {sourcePhotos.length > 0 && (
                      <div className="print-source-photos">
                        {sourcePhotos.map((src, idx) => (
                          <img
                            key={idx}
                            src={src}
                            alt={`原题配图 ${idx + 1}`}
                          />
                        ))}
                      </div>
                    )}
                  </section>
                )}
                {curVer?.methodology_key && (
                  <section className="print-card print-idea-card">
                    <h4 className="print-card-title">核心思路</h4>
                    <Rich text={curVer.methodology_key} />
                  </section>
                )}
                {(() => {
                  const steps: Data[] = Array.isArray(curVer?.steps) ? curVer.steps : [];
                  const approaches: Data[] = Array.isArray(data.verification_summary?.approaches)
                    ? data.verification_summary.approaches
                    : [];
                  const finalAnswers: string[] = Array.isArray(data.verification_summary?.final_answers)
                    ? data.verification_summary.final_answers.filter(Boolean)
                    : [];
                  const summaryAnswer: string = String(data.verification_summary?.summary_answer || '').trim();
                  const fallbackSummary: string = String(curVer?.fallback_summary || '').trim();
                  const stemText: string = String(
                    data.verification_summary?.stem_text || data.prompt_text || '',
                  ).trim();
                  const showFallbackSummary =
                    steps.length === 0 &&
                    approaches.length === 0 &&
                    Boolean(fallbackSummary) &&
                    fallbackSummary !== summaryAnswer &&
                    fallbackSummary !== stemText;
                  return (
                    <>
                      {(steps.length > 0 || approaches.length > 0 || showFallbackSummary) && (
                        <section className="print-section print-solution-section">
                          <h4 className="print-section-heading">完整解析</h4>
                          {steps.length > 0 && (
                            <ol className="print-step-list">
                              {steps.map((step: Data, idx: number) => (
                                <li key={step.step_id || idx} className="print-step-item">
                                  <span className="print-step-num">{idx + 1}</span>
                                  <div className="print-step-body">
                                    {step.title && <strong className="print-step-title">{step.title}</strong>}
                                    {step.action_what && <Rich text={step.action_what} />}
                                    {step.thinking_why && (
                                      <div className="print-step-pitfall">
                                        <strong>思路提示：</strong>
                                        <Rich text={step.thinking_why} />
                                      </div>
                                    )}
                                  </div>
                                </li>
                              ))}
                            </ol>
                          )}
                          {steps.length === 0 && approaches.length > 0 && (
                            <div className="print-approaches">
                              {approaches.map((approach: Data, aIdx: number) => {
                                const milestones: Data[] = Array.isArray(approach.milestones)
                                  ? approach.milestones
                                  : [];
                                return (
                                  <div key={approach.id || aIdx} className="print-approach-card">
                                    {approach.name && (
                                      <div className="print-approach-head">
                                        {approaches.length > 1 && (
                                          <span className="print-approach-badge">解法 {aIdx + 1}</span>
                                        )}
                                        <h5>{approach.name}</h5>
                                      </div>
                                    )}
                                    {milestones.length > 0 && (
                                      <ol className="print-step-list">
                                        {milestones.map((m: Data, mIdx: number) => (
                                          <li key={m.id || mIdx} className="print-step-item">
                                            <span className="print-step-num">{mIdx + 1}</span>
                                            <div className="print-step-body">
                                              {m.goal && <Rich text={m.goal} />}
                                              {m.canonical_target && (
                                                <div className="print-step-target">
                                                  <Rich text={m.canonical_target} />
                                                </div>
                                              )}
                                              {Array.isArray(m.common_pitfalls) && m.common_pitfalls.length > 0 && (
                                                <p className="print-step-pitfall">
                                                  <strong>易错提示：</strong>
                                                  {m.common_pitfalls.join('；')}
                                                </p>
                                              )}
                                            </div>
                                          </li>
                                        ))}
                                      </ol>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}
                          {showFallbackSummary && (
                            <div className="print-card">
                              <Rich text={fallbackSummary} />
                            </div>
                          )}
                        </section>
                      )}
                      {(finalAnswers.length > 0 || summaryAnswer) && (
                        <section className="print-card print-final-answer">
                          <h4 className="print-card-title">参考答案</h4>
                          {finalAnswers.length > 0 ? (
                            <Rich
                              text={finalAnswers
                                .map((a, i) => formatAnswerLine(a, i, finalAnswers.length))
                                .join('\n\n')}
                            />
                          ) : (
                            <Rich text={summaryAnswer} />
                          )}
                        </section>
                      )}
                    </>
                  );
                })()}
              </article>
            </div>
          )}
        </>
      )}
    </section>
  );
}
