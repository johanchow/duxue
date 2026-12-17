import { useEffect, useEffectEvent, useState } from 'react';
import { readArtifact } from '../../../api/artifacts';
import type { Data, Resource } from '../../../api/resources';
import { getActiveLocale } from '../../../i18n/messages.ts';
import {
  nextTransientRetryDelayMs,
  shouldRetryCoursewarePoll,
} from './pollingPolicy';

export function useArtifactWorkbench(
  resource: Resource,
  reload: number,
  loaded: (snapshot?: Data) => void,
) {
  const onLoaded = useEffectEvent(loaded);
  const cw = resource.artifact_type === 'interactive_courseware',
    path =
      (cw ? 'guardian/courseware/' : 'v1/artifacts/') + resource.artifact_id;
  const [data, setData] = useState<Data>(),
    [actionError, setError] = useState(''),
    [loadError, setLoadError] = useState(''),
    [epoch, setEpoch] = useState(0),
    [stageLog, setStageLog] = useState<
      Array<{ stage: string; message: string }>
    >([]);
  useEffect(() => {
    setStageLog([]);
  }, [resource.artifact_id]);
  useEffect(() => {
    let live = true,
      timer: ReturnType<typeof setTimeout>,
      mediaEvents: EventSource | undefined,
      consecutiveFailures = 0,
      hasLoaded = false,
      wasInFlight = false;
    async function load() {
      try {
        const d = await readArtifact(path, resource.version);
        if (!live) return;
        consecutiveFailures = 0;
        hasLoaded = true;
        setLoadError('');
        setData(d);
        const number = cw ? d.current_version?.version_no : d.version;
        const latest = d.active_version ?? number;
        onLoaded({
          id: resource.artifact_id,
          requested: resource.version,
          title: d.title,
          number,
          courseware: cw,
          canAskStage: cw && d.current_version?.rendered_html?.includes('data-mathstage-lib="state"'),
          path,
          stateRevision: d.state_revision,
          editable: Boolean(
            number &&
            number === latest &&
            !d.active_revision_pending &&
            (!cw || d.status === 'ready'),
          ),
        });
        if (['queued', 'running'].includes(d.media_status)) {
          mediaEvents = new EventSource('/api/' + path + '/media-events');
          mediaEvents.onmessage = (event) => {
            if (!live) return;
            let status: unknown;
            try {
              status = JSON.parse(event.data)?.status;
            } catch {
              return;
            }
            if (typeof status !== 'string' || !status) return;
            if (status === 'queued' || status === 'running') {
              setData(
                (current) =>
                  current && {
                    ...current,
                    media_status: status,
                    media_message:
                      getActiveLocale() === 'en-US'
                        ? status === 'running'
                          ? 'Generating illustration…'
                          : 'Illustration queued'
                        : status === 'running'
                          ? '正在生成插画'
                          : '插画已排队',
                  },
              );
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
        wasInFlight = Boolean(inFlight);
        if (inFlight) {
          const ps = d.production_status;
          const en = getActiveLocale() === 'en-US';
          const msg =
            ps?.message ||
            (d.active_revision_pending
              ? en
                ? 'Revising interactive stage…'
                : '正在修订互动课件…'
              : en
                ? 'Preparing interactive stage…'
                : '正在准备制作互动课件…');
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
        if (!live) return;
        if (
          shouldRetryCoursewarePoll({
            isCourseware: cw,
            wasInFlight,
            hasLoaded,
            consecutiveFailures,
            error: e,
          })
        ) {
          consecutiveFailures += 1;
          timer = setTimeout(load, nextTransientRetryDelayMs(consecutiveFailures));
          return;
        }
        setLoadError((e as Error).message);
      }
    }
    load();
    return () => {
      live = false;
      mediaEvents?.close();
      clearTimeout(timer);
    };
  }, [path, epoch, cw, resource.version, reload]);
  return {
    cw,
    path,
    data,
    error: loadError || actionError,
    setError,
    setEpoch,
    stageLog,
  };
}
