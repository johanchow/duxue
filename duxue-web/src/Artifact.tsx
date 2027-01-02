import { MaterialPicker } from './features/chat/MaterialPicker';
import { CoursewareProblemCard } from './features/artifact/components/CoursewareProblemCard';
import { buildProblemCardModel, teachingModeLabel } from './features/artifact/problemCardModel';
import type { Data, Resource } from './api/resources';
import { useArtifactWorkbench } from './features/artifact/hooks/useArtifactWorkbench';
import { BlockRenderer } from './renderers/blocks/BlockRenderer';
import { type ArtifactBlock } from './api/artifact-block';
import { MathStageHost } from './renderers/MathStageHost';
import type { StageReaderRef, StageSelection } from './api/mathstage';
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

export function Artifact({
  openDelivery,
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
  onPickBlock, snapshotRef,
}: {
  openDelivery: (target: {id: string; version: number}) => void;
  resource: Resource;
  reload: number;
  loaded: (snapshot?: Data) => void;
  selectVersion: (version?: number) => void;
  editInConversation: (selection?: {anchor: string; index: number; version: number}) => void;
  editRetryPrompt: (prompt: string) => void;
  close: () => void;
  refresh: () => void;
  derive: (prompt: string, kind: string, refs: Data[]) => void;
  retryCourseware?: (prompt: string) => Promise<void> | void;
  snapshotRef?: StageReaderRef;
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
    [dismissedRevErr, setDismissedRevErr] = useState(''),
    [pickerActive, setPickerActive] = useState(false),
    [acceptedVersion, setAcceptedVersion] = useState<number | null>(null),
    [showDiffOverlay, setShowDiffOverlay] = useState(true),
    [holdingCssCompare, setHoldingCssCompare] = useState(false),
    [docLayout, setDocLayout] = useState<'scroll' | 'paged'>('scroll'),
    [pagedIndex, setPagedIndex] = useState(0);
  const actionMenu = useRef<HTMLDetailsElement>(null);
  function closeMenu() {
    if (actionMenu.current) actionMenu.current.open = false;
  }
  useEffect(() => {
    setAcceptedVersion(null);
    setPagedIndex(0);
  }, [resource.artifact_id]);
  useEffect(() => {
    if (data?.layout_mode === 'paged') setDocLayout('paged');
    else setDocLayout('scroll');
    setPagedIndex(0);
  }, [resource.artifact_id, data?.layout_mode]);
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
  const problemCard = cw ? buildProblemCardModel(data) : null;
  const coursewareModeBadge = cw ? teachingModeLabel(data?.teaching_mode, locale) : null;
  const review = () => {
    if (cw) void document.documentElement.requestFullscreen?.().catch(() => {});
    openDelivery({ id: resource.artifact_id, version, ...(cw ? { directPresent: true } : {}) });
  };
  const paperDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (deleting && !paperDialog.current?.open) paperDialog.current?.showModal();
  }, [deleting]);
  return (
    <section className="paper">
      <div className="paperhead">
        <div className="paper-heading">
          <div className="paper-identity">
            <small>{coursewareModeBadge || artifactLabels[resource.artifact_type] || pick('教学资源', 'Resource')}</small>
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
            {cw && hasCourseware && !historical && onPickBlock && (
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
            {version && (!cw || hasCourseware) && (
              <button className="primary" onClick={review}>{pick('全屏授课', 'Present')}</button>
            )}
            {data && !historical && (!cw || hasCourseware) && (
              <button
                type="button"
                className={saved ? 'paper-saved-btn' : 'paper-save-btn'}
                disabled={busy || saved}
                onClick={() => void command('save')}
              >
                {saved ? pick('已保存', 'Saved') : pick('保存到资源库', 'Save to Library')}
              </button>
            )}
            {data && (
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
                  {version && <button onClick={review}>{pick('打印 / PDF', 'Print / PDF')}</button>}
                  {!cw && !historical && ['pdf', 'docx', 'pptx', 'png'].map((format) => (
                    <a key={format} href={`/api/v1/artifacts/${resource.artifact_id}/export?format=${format}&version=${version}&audience=teacher`}
                      download onClick={closeMenu}>{pick('教师原稿 ', 'Teacher original ')}{format.toUpperCase()}</a>
                  ))}
                </div>
              </details>
            )}
            <button className="paper-close" aria-label={pick('关闭资源', 'Close')} title={pick('关闭资源', 'Close')} onClick={close}>×</button>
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
                {problemCard && (
                  <CoursewareProblemCard
                    coursewareId={resource.artifact_id}
                    model={problemCard}
                    isDrafting={Boolean(data.active_revision_pending)}
                  />
                )}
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
                {deliveryGrade !== 'verified' && (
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
                {curVer?.methodology_key && (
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
                    teaching={curVer?.teaching} snapshotRef={snapshotRef} artifactId={resource.artifact_id} version={curVer?.version_no}
                    htmlStage={htmlStage} title={data.title || resource.title || '互动课件'}
                    screenshot={curVer?.fallback_screenshot} summary={curVer?.fallback_summary}
                    presentation={false}
                    pickerActive={pickerActive}
                    holdCompareCss={holdingCssCompare}
                    diffOverlay={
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
            ) : problemCard ? (
              <div className="mathstage-wrap">
                <CoursewareProblemCard
                  coursewareId={resource.artifact_id}
                  model={problemCard}
                  isDrafting={true}
                />
              </div>
            ) : null
          ) : (
            <div className={source ? 'review' : ''}>
              {source && (
                <figure>
                  <ImagePreview src={source + (page - 1)} alt={'作业原页 ' + page}
                    overlay={data.blocks?.map((item: Data, index: number) => {
                      if (item.kind !== 'grading_item' || item.page !== page || !item.mark_anchor) return null;
                      const symbol = ({correct: '✓', incorrect: '✗', partial: '△', needs_manual_review: '?'} as Record<string,string>)[item.status];
                      if (!symbol) return null;
                      const [x, y] = item.mark_anchor;
                      return <span key={index} className="worksheet-pin" data-status={item.status}
                        aria-label={item.label + ' · ' + verificationLabels[item.status]}
                        style={{left: x * 100 + '%', top: y * 100 + '%'}}
                      >{symbol}{item.badge_no}</span>;
                    })} />
                  <figcaption>
                    <select aria-label="原卷页码" value={page} onChange={(event) => setPage(Number(event.target.value))}>
                      {Array.from({ length: data.page_count || Math.max(1, ...gradingItems.map((item) => item.page || 1)) }, (_, i) =>
                        <option key={i} value={i + 1}>第 {i + 1} 页</option>)}
                    </select>
                  </figcaption>
                  {gradingItems.filter(item => item.page === page && item.status !== 'correct').map((item, index) => (
                    <div key={index} className="worksheet-reason">
                      <strong>#{item.badge_no} · {item.label}　{verificationLabels[item.status]}</strong>
                      <Rich text={item.explanation} />
                      {item.status !== 'needs_manual_review' && item.reference_answers &&
                        <Rich text={pick('参考答案　', 'Reference answer　') + Object.values(item.reference_answers).join('；')} />}
                    </div>
                  ))}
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
                {data.blocks && data.blocks.length > 1 && (
                  <div className="review-summary" aria-label={pick('阅读模式', 'DocShell layout')}>
                    <button
                      type="button"
                      aria-pressed={docLayout === 'scroll'}
                      onClick={() => setDocLayout('scroll')}
                    >
                      {pick('流式阅读', 'Scroll')}
                    </button>
                    <button
                      type="button"
                      aria-pressed={docLayout === 'paged'}
                      onClick={() => {
                        setDocLayout('paged');
                        setPagedIndex(0);
                      }}
                    >
                      {pick('分屏翻页', 'Paged')}
                    </button>
                    {docLayout === 'paged' && (
                      <>
                        <button
                          type="button"
                          disabled={pagedIndex <= 0}
                          onClick={() => setPagedIndex((n) => Math.max(0, n - 1))}
                        >
                          {pick('上一页', 'Prev')}
                        </button>
                        <span>
                          {pagedIndex + 1} / {data.blocks.length}
                        </span>
                        <button
                          type="button"
                          disabled={pagedIndex >= data.blocks.length - 1}
                          onClick={() =>
                            setPagedIndex((n) =>
                              Math.min((data.blocks?.length || 1) - 1, n + 1),
                            )
                          }
                        >
                          {pick('下一页', 'Next')}
                        </button>
                      </>
                    )}
                  </div>
                )}
                {(docLayout === 'paged' && data.blocks?.length
                  ? [
                      {
                        block: data.blocks[Math.min(pagedIndex, data.blocks.length - 1)],
                        index: Math.min(pagedIndex, data.blocks.length - 1),
                      },
                    ]
                  : (data.blocks || []).map((block: ArtifactBlock, index: number) => ({
                      block,
                      index,
                    }))
                ).map(({ block, index: i }: { block: ArtifactBlock; index: number }) => (
                  <div key={block.block_id || i}>
                    {!historical && data.revision_anchors?.[i] && (
                      <button type="button" className="revise-block"
                        disabled={busy || ['queued', 'running'].includes(data.media_status)}
                        onClick={() => editInConversation({anchor: data.revision_anchors[i], index: i, version})}>
                        {pick(`只改第 ${i + 1} 段`, `Edit block ${i + 1}`)}
                      </button>
                    )}
                    <BlockRenderer
                      block={block}
                      mediaMessage={data.media_message}
                      busy={busy}
                      reviewFilter={reviewFilter}
                      setPage={setPage}
                      continueFrom={continueFrom}
                      onOpenStage={(ref) =>
                        openDelivery({ id: ref.artifact_id, version: ref.version })
                      }
                    />
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
