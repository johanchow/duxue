import {
  stageEvent, readStageParameters, injectMathStageCsp, type StageReaderRef,
  type LocalizedDiffMeta,
  type StageSelection,
} from '../api/mathstage';
import { useEffect, useRef, useState } from 'react';
import { StageNarration } from './StageNarration';
import type { TeachingPlan } from '../api/mathstage';
import { useI18n } from '../i18n';

export function MathStageHost({
  htmlStage, teaching,
  title,
  screenshot,
  summary,
  presentation,
  pickerActive = false,
  diffOverlay,
  holdCompareCss = false,
  onSelectBlock, snapshotRef, artifactId, version,
}: {
  htmlStage: string; teaching?: TeachingPlan;
  title: string;
  screenshot?: string;
  summary?: string;
  presentation: boolean;
  pickerActive?: boolean;
  diffOverlay?: { active: boolean; diff: LocalizedDiffMeta | null };
  holdCompareCss?: boolean;
  snapshotRef?: StageReaderRef; artifactId?: string; version?: number;
  onSelectBlock?: (selection: StageSelection) => void;
}) {
  const [stageHeight, setStageHeight] = useState<number | null>(null);
  const [stageError, setStageError] = useState('');
  const { pick } = useI18n();
  const stop = useRef<((asking?: boolean) => void) | null>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  useEffect(() => {
    const frame = frameRef.current;
    if (!snapshotRef || !artifactId || !version || !frame || stageError ||
        !htmlStage.includes('data-mathstage-lib="state"')) return;
    const reader = {
      id: artifactId, version,
      async read() {
        if (!frame.contentWindow || !frame.isConnected) return;
        stop.current?.(true);
        const values = await readStageParameters(frame.contentWindow);
        if (snapshotRef.current === reader && frame.isConnected) return values;
      },
    };
    snapshotRef.current = reader;
    return () => { if (snapshotRef.current === reader) snapshotRef.current = null; };
  }, [snapshotRef, artifactId, version, htmlStage, stageError]);
  const stageSeenAt = useRef(0);
  const stageReady = useRef(false);
  const onSelectRef = useRef(onSelectBlock);
  onSelectRef.current = onSelectBlock;
  useEffect(() => {
    frameRef.current?.contentWindow?.postMessage(
      { type: 'mathstage:picker', enabled: !!pickerActive },
      '*',
    );
  }, [pickerActive]);
  useEffect(() => {
    if (!stageReady.current) return;
    frameRef.current?.contentWindow?.postMessage(
      {
        type: 'mathstage:diff-overlay',
        active: Boolean(diffOverlay?.active && diffOverlay?.diff),
        diff: diffOverlay?.diff || null,
      },
      '*',
    );
  }, [diffOverlay?.active, diffOverlay?.diff]);
  useEffect(() => {
    if (!stageReady.current) return;
    frameRef.current?.contentWindow?.postMessage(
      { type: 'mathstage:hold-compare-css', holding: !!holdCompareCss },
      '*',
    );
  }, [holdCompareCss]);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (!frameRef.current || e.source !== frameRef.current.contentWindow)
        return;
      const msg = stageEvent(e.data);
      if (msg?.type === 'mathstage:interaction') stop.current?.();
      if (!msg) return;
      if (
        msg.type === 'mathstage:ready' ||
        msg.type === 'mathstage:heartbeat'
      ) {
        stageReady.current = true;
        stageSeenAt.current = Date.now();
        if (msg.type === 'mathstage:ready') {
          if (pickerActive) {
            frameRef.current?.contentWindow?.postMessage(
              { type: 'mathstage:picker', enabled: true },
              '*',
            );
          }
          if (diffOverlay?.active && diffOverlay?.diff) {
            frameRef.current?.contentWindow?.postMessage(
              {
                type: 'mathstage:diff-overlay',
                active: true,
                diff: diffOverlay.diff,
              },
              '*',
            );
          }
        }
      } else if (msg.type === 'mathstage:size' && msg.height !== undefined) {
        const clamped = Math.max(
          480,
          Math.min(1200, Math.ceil(msg.height) + 24),
        );
        setStageHeight(clamped);
      } else if (msg.type === 'mathstage:error') {
        setStageError(String(msg.message || pick('互动舞台运行异常', 'Interactive stage runtime error')));
      } else if (msg.type === 'mathstage:selected' && msg.selector) {
        onSelectRef.current?.({
          selector: msg.selector,
          tag: msg.tag || 'div',
          textExcerpt: msg.textExcerpt || '',
          htmlExcerpt: msg.htmlExcerpt || '',
          anchorId: msg.anchorId,
          blockId: msg.blockId,
          anchorKind: msg.anchorKind,
        });
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [pickerActive, diffOverlay?.active, diffOverlay?.diff]);
  useEffect(() => {
    if (stageError) return;
    stageReady.current = false;
    stageSeenAt.current = Date.now();
    const check = () => {
      if (document.hidden) {
        stageSeenAt.current = Date.now();
        return;
      }
      const limit = stageReady.current ? 7000 : 10000;
      if (Date.now() - stageSeenAt.current > limit) {
        setStageError(
          stageReady.current
            ? pick('互动舞台失去响应', 'Interactive stage stopped responding')
            : pick('互动舞台启动超时', 'Interactive stage timed out'),
        );
      }
    };
    const resume = () => {
      stageSeenAt.current = Date.now();
    };
    const timer = setInterval(check, 1000);
    document.addEventListener('visibilitychange', resume);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', resume);
    };
  }, [htmlStage, stageError]);
  return stageError ? (
    <figure className="mathstage-fallback">
      {screenshot && (
        <img src={screenshot} alt={title} style={{ maxWidth: '100%' }} />
      )}
      <figcaption>
        {pick('互动舞台运行时已安全降级：', 'Interactive stage fell back safely: ')}{stageError}
        {summary ? `（${summary}）` : ''}
      </figcaption>
      <button onClick={() => setStageError('')}>{pick('重新加载互动舞台', 'Reload Stage')}</button>
    </figure>
  ) : (
    <>
    {teaching && (teaching.intro || teaching.guides?.length || Object.keys(teaching.questions).length > 0) &&
      <StageNarration plan={teaching} frame={frameRef} stop={stop} disabled={pickerActive} />}
    <iframe
      ref={frameRef}
      className="mathstage-frame"
      style={
        !presentation && stageHeight
          ? { height: stageHeight + 'px' }
          : undefined
      }
      title={title}
      sandbox="allow-scripts"
      srcDoc={injectMathStageCsp(htmlStage)}
    />
    </>
  );
}
