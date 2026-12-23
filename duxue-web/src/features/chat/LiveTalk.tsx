import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type Engine from 'aliyun-auikit-aicall';
import { talkApi, type Talk } from '../../api/live-talk';
import { useI18n } from '../../i18n';
import { BoardCaptions } from './boardCaptions';
import { bindCallExit, watchTurnControls } from './turnControls';
import { Meeting } from './Meeting';
import { watchAudio, type Sound } from './callAudio';
import styles from './LiveTalk.module.css';

type Note = { id: string; content: string; mine: boolean };

export function LiveTalk({
  initial,
  thread,
  dismiss,
}: {
  initial: string;
  thread: string;
  dismiss: () => void;
}) {
  const { pick } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const api = useRef(talkApi(thread)).current;
  const leaving = useRef(false);
  const engine = useRef<Engine | null>(null);
  const liveId = useRef('');
  const callTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const [goal, setGoal] = useState(initial);
  const lastGoal = useRef(initial);
  const [speechRate, setSpeechRate] = useState(1.0);
  const [saved, setSaved] = useState<string[]>([]);
  const [review, setReview] = useState(true);
  const [recording, setRecording] = useState(false);
  const [audioUrl, setAudioUrl] = useState('');
  const [talk, setTalk] = useState<Talk>();
  const [notes, setNotes] = useState<Note[]>([]);
  const audio = useRef<ReturnType<typeof watchAudio> | null>(null);
  const [sound, setSound] = useState<Sound>('waiting');
  const [ai, setAI] = useState(false);
  const [me, setMe] = useState(false);
  const [heard, setHeard] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const silence = useRef<
    Partial<Record<'ai' | 'me', ReturnType<typeof setTimeout>>>
  >({});
  function stopAudio() {
    audio.current?.dispose();
    audio.current = null;
    clearTimeout(silence.current.me);
    clearTimeout(silence.current.ai);
  }
  const [controlsReady, setControlsReady] = useState(false);
  const [manual, setManual] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [changing, setChanging] = useState(false);
  const controlTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const [muted, setMuted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [caption, setCaption] = useState('');

  const active = talk?.status === 'active';
  const ended = talk?.status === 'ended';

  async function finish() {
    const id = liveId.current;
    if (!id) return;
    liveId.current = '';
    stopAudio();
    clearTimeout(callTimer.current);
    clearTimeout(controlTimer.current);
    const rtc = engine.current;
    engine.current = null;
    const end = api.end(id);
    void rtc
      ?.handup()
      .catch(() => {})
      .finally(() => rtc.destroy().catch(() => {}));
    try {
      setTalk(await end);
    } catch {
      setError(
        pick(
          '未确认挂断，服务端将尝试清理。',
          'End not confirmed. Server cleanup will retry.',
        ),
      );
      setTalk((old) => old && { ...old, status: 'ended' });
    }
  }

  useEffect(() => {
    dialog.current?.showModal();
    leaving.current = false;
    return bindCallExit(window, () => {
      leaving.current = true;
      stopAudio();
      void finish();
    });
  }, []);
  useEffect(() => {
    const waitingReview =
      ended &&
      talk &&
      ['pending', 'processing'].includes(talk.review_status);
    const waitingAudio = ended && talk && talk.recording && !talk.audio_ready;
    if (!waitingReview && !waitingAudio) return;
    let cancelled = false;
    const timer = setInterval(() => {
      api
        .get(talk.session_id)
        .then((next) => {
          if (cancelled) return;
          setError('');
          setTalk(next);
        })
        .catch((e) => {
          if (!cancelled) setError(e.message);
        });
    }, 4000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [talk, ended]);

  useEffect(() => {
    if (!ended || !talk?.recording || !talk.audio_ready || audioUrl) return;
    let cancelled = false;
    api
      .audio(talk.session_id)
      .then((res) => {
        if (!cancelled) setAudioUrl(res.url);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [ended, talk?.session_id, talk?.recording, talk?.audio_ready, audioUrl]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : pick('操作未完成', 'Action failed'),
      );
    } finally {
      setBusy(false);
    }
  }

  function saveButton(id: string) {
    return (
      <button
        disabled={busy || saved.includes(id)}
        onClick={() =>
          run(async () => {
            await api.save(id);
            setSaved((ids) => [...ids, id]);
          })
        }
      >
        {saved.includes(id)
          ? pick('报告已保存', 'Saved')
          : pick('保存复盘报告', 'Save report')}
      </button>
    );
  }

  async function prepare() {
    const text = goal.trim();
    if (!text) return;
    if (!talk) lastGoal.current = text;
    const next = talk
      ? await api.answer(talk, text)
      : await api.prepare(text, review, 15, '', false, speechRate, recording);
    setTalk(next);
    setGoal('');
  }

  async function join() {
    if (!talk) return;
    const { default: SDK, AICallAgentType } = await import(
      'aliyun-auikit-aicall/dist/index.es.js'
    );
    if (leaving.current) return;
    const rtc = new SDK();
    const id = talk.session_id;
    engine.current = rtc;
    setControlsReady(false);
    audio.current = watchAudio(rtc, setSound, (who) => {
      const set = who === 'me' ? setMe : setAI;
      if (who === 'me') setHeard(true);
      set(true);
      clearTimeout(silence.current[who]);
      silence.current[who] = setTimeout(() => set(false), 480);
    });
    rtc.on('agentStateChanged', (state) => {
      if (engine.current === rtc) setThinking(state === 2);
    });
    rtc.on('localAudioMuteResult', (result) => {
      if (engine.current !== rtc) return;
      if (!result.success)
        setError(
          pick('麦克风切换失败，请检查权限。', 'Microphone change failed.'),
        );
      if (result.isMute) setMe(false);
    });
    watchTurnControls(
      rtc,
      () => engine.current === rtc,
      () => setControlsReady(true),
    );
    rtc.on('receivedAgentCustomMessage', (data) => {
      if (
        data.type !== 'board_message' ||
        typeof data.content !== 'string' ||
        typeof data.message_id !== 'string' ||
        data.content.length > 4000
      )
        return;
      const note = { id: data.message_id, content: data.content, mine: false };
      setNotes((old) =>
        old.some((n) => n.id === note.id) ? old : [...old, note],
      );
    });
    rtc.on('pushToTalkChanged', (enabled) => {
      clearTimeout(controlTimer.current);
      setChanging(false);
      setManual(enabled);
      if (!enabled) setSpeaking(false);
    });
    let frames: BoardCaptions | undefined;
    rtc.on('agentSubtitleNotify', ({ sentenceId, text, end }) => {
      if (engine.current !== rtc) return;
      const frame = frames?.read(sentenceId, text, end);
      const spoken = frame?.caption ?? text;
      if (spoken.trim()) setCaption(spoken);
      if (frame?.note) {
        const note = {
          id: 'caption:' + sentenceId,
          content: frame.note,
          mine: false,
        };
        setNotes((old) => [...old, note]);
      }
    });
    rtc.on('callEnd', () => {
      void finish();
    });
    rtc.on('errorOccurred', () => {
      setError(
        pick(
          '语音连接中断，请检查麦克风和网络。',
          'Check your microphone and network.',
        ),
      );
      void finish();
    });
    try {
      if (!window.isSecureContext || !navigator.mediaDevices)
        throw new Error('insecure');
      await rtc.init(AICallAgentType.VoiceAgent);
      void navigator.mediaDevices
        .enumerateDevices()
        .then((items) => {
          if (engine.current === rtc)
            setDevices(items.filter((d) => d.kind === 'audioinput'));
        })
        .catch(() => {});
      if (leaving.current) {
        await rtc.destroy();
        return;
      }
      const room = await api.join(id, talk.revision);
      liveId.current = id;
      if (leaving.current) return finish();
      callTimer.current = setTimeout(
        () => void finish(),
        (talk.minutes ?? 15) * 60000,
      );
      if (room.board_protocol === 'caption_v1') frames = new BoardCaptions();
      await rtc.call(room.user_id, {
        instanceId: room.instance_id,
        channelId: room.channel_id,
        userId: room.agent_user_id,
        rtcToken: room.token,
        agentType: AICallAgentType.VoiceAgent,
      });
      audio.current?.joined();
      if (liveId.current === id) setTalk({ ...talk, status: 'active' });
    } catch (error) {
      stopAudio();
      if (liveId.current === id) await finish();
      else if (engine.current === rtc) {
        engine.current = null;
        await rtc.destroy().catch(() => {});
      }
      if ((error as { status?: number })?.status === 409) {
        setTalk(undefined);
        throw error;
      }
      if (!window.isSecureContext || !navigator.mediaDevices)
        throw new Error(
          pick(
            '请通过 HTTPS 或 localhost 打开页面以使用麦克风。',
            'Use HTTPS or localhost for microphone access.',
          ),
        );
      throw new Error(
        pick(
          '未能接通，请检查麦克风权限和网络。',
          'Could not connect. Check microphone access and network.',
        ),
      );
    }
  }

  function changeMode() {
    if (!controlsReady || muted || changing || speaking) return;
    setChanging(true);
    controlTimer.current = setTimeout(() => {
      setChanging(false);
      setError(
        pick('未收到发言模式确认，请重试。', 'Mode change not confirmed.'),
      );
    }, 5000);
    if (!engine.current?.enablePushToTalk(!manual)) {
      clearTimeout(controlTimer.current);
      setChanging(false);
      setError(pick('无法切换发言模式。', 'Could not switch speaking mode.'));
    }
  }

  function toggleTurn() {
    const ok = speaking
      ? engine.current?.finishPushToTalk()
      : engine.current?.startPushToTalk();
    if (ok) {
      if (speaking) setMuted(false);
      setSpeaking(!speaking);
    } else setError(pick('未能切换发言状态。', 'Could not change turn.'));
  }

  async function send(content: string) {
    if (!content || !liveId.current) return;
    const id = crypto.randomUUID();
    const result = await api.message(liveId.current, content, id);
    if (result.status !== 'submitted')
      throw new Error(
        pick(
          '未确认收到，请先等待回应。',
          'Delivery uncertain. Wait for a reply.',
        ),
      );
    setNotes((old) => [...old, { id, content, mine: true }]);
  }

  return createPortal(
    <dialog
      ref={dialog}
      className={active ? styles.fullscreen : styles.dialog}
      aria-label={pick('实时对谈', 'Live conversation')}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy && !active) dismiss();
      }}
    >
      {!active && (
        <header>
          <strong>{pick('实时对谈', 'Live conversation')}</strong>
          {!active && (
            <button
              disabled={busy}
              onClick={dismiss}
              aria-label={pick('关闭', 'Close')}
            >
              ×
            </button>
          )}
        </header>
      )}
      {active ? (
        <Meeting
          goal={goal}
          notes={notes}
          sound={sound}
          me={me}
          ai={ai}
          heard={heard}
          aiFirst={talk.ai_first}
          thinking={thinking}
          ready={controlsReady}
          manual={manual}
          speaking={speaking}
          changing={changing}
          busy={busy}
          error={error}
          muted={muted}
          speechRate={speechRate}
          caption={caption}
          devices={devices}
          onResume={() => void audio.current?.resume()}
          onDevice={(id) =>
            void run(async () => {
              await engine.current?.switchMicrophone(id);
              setHeard(false);
            })
          }
          onMode={changeMode}
          onTurn={toggleTurn}
          onEnd={() => void finish()}
          onSpeechRate={(rate) => {
            setSpeechRate(rate);
            engine.current?.updateTtsSpeechRate(rate);
          }}
          onMute={() =>
            void run(async () => {
              const nextMuted = !muted;
              await engine.current?.mute(nextMuted);
              setMuted(nextMuted);
              if (nextMuted) {
                clearTimeout(silence.current.me);
                setMe(false);
              }
            })
          }
          send={async (text) => {
            let ok = false;
            await run(async () => {
              await send(text);
              ok = true;
            });
            return ok;
          }}
        />
      ) : ended ? (
        <>
          <h2>{pick('对谈已结束', 'Conversation ended')}</h2>
          <p>
            {talk.review ||
              (talk.review_status === 'skipped'
                ? pick('本次未请求复盘。', 'No review requested.')
                : ['pending', 'processing'].includes(talk.review_status)
                  ? pick('正在准备复盘…', 'Preparing review…')
                  : pick(
                      '当前记录不足或复盘未完成。',
                      'Review unavailable or insufficient evidence.',
                    ))}
          </p>
          {talk.recording && (
            <div className={styles.audioPlayer}>
              <strong>{pick('整通原声回放', 'Full call recording')}</strong>
              {audioUrl ? (
                <audio controls src={audioUrl} />
              ) : talk.audio_ready ? (
                <button
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      const res = await api.audio(talk.session_id);
                      setAudioUrl(res.url);
                    })
                  }
                >
                  {pick('加载原声录音', 'Load recording')}
                </button>
              ) : (
                <p>
                  {pick(
                    '正在归档整通录音，稍后可在此回放…',
                    'Archiving full call recording…',
                  )}
                </p>
              )}
            </div>
          )}
          {talk.review_status === 'complete' && saveButton(talk.session_id)}
          {talk.review_status === 'failed' && (
            <button
              disabled={busy}
              onClick={() =>
                run(async () => {
                  setTalk(await api.retryReview(talk.session_id));
                })
              }
            >
              {pick('重试复盘', 'Retry review')}
            </button>
          )}
          <button onClick={dismiss}>{pick('返回对话', 'Back to chat')}</button>
        </>
      ) : (
        <>
          <h2>{pick('这次想怎么聊？', 'What would you like to try?')}</h2>
          <textarea
            value={goal}
            maxLength={4000}
            disabled={busy}
            rows={4}
            placeholder={
              talk?.status === 'clarify'
                ? pick('回答上面的问题', 'Answer the question')
                : talk?.status === 'ready'
                  ? pick(
                      '如需补充或修改本场安排，可在此重新输入',
                      'Enter any changes or additions here',
                    )
                  : pick(
                      '比如，用英语陪我练习点餐对话，你扮演餐厅服务员，我卡住时再提示。',
                      'For example, practice ordering food in English—play the waiter and give hints if I get stuck.',
                    )
            }
            onChange={(e) => setGoal(e.target.value)}
          />
          <div className={styles.optionBar}>
            <label className={styles.reportCheck}>
              <input
                type="checkbox"
                checked={review}
                disabled={busy}
                onChange={(e) => {
                  setReview(e.target.checked);
                  if (talk) {
                    if (!goal.trim() && lastGoal.current) {
                      setGoal(lastGoal.current);
                    }
                    setTalk(undefined);
                  }
                }}
              />
              <span>{pick('是否需要报告', 'Generate a report afterwards')}</span>
            </label>
            <label className={styles.reportCheck}>
              <input
                type="checkbox"
                checked={recording}
                disabled={busy || talk?.recording_available === false}
                onChange={(e) => {
                  setRecording(e.target.checked);
                  if (talk) {
                    if (!goal.trim() && lastGoal.current) {
                      setGoal(lastGoal.current);
                    }
                    setTalk(undefined);
                  }
                }}
              />
              <span>
                {pick('授权整通录音（会后回放）', 'Record full audio')}
              </span>
            </label>
          </div>
          {talk?.status === 'clarify' && talk.preview && (
            <p aria-live="polite">{talk.preview}</p>
          )}
          {talk?.status === 'ready' &&
            (talk.goal ||
              talk.method ||
              talk.material ||
              talk.language ||
              talk.role) && (
              <div className={styles.planCard}>
                <strong>{pick('本场对谈确认', 'Session summary')}</strong>
                <dl className={styles.planGrid}>
                  {talk.goal && (
                    <>
                      <dt>{pick('目标', 'Goal')}</dt>
                      <dd>{talk.goal}</dd>
                    </>
                  )}
                  {talk.method && (
                    <>
                      <dt>{pick('方式', 'Method')}</dt>
                      <dd>{talk.method}</dd>
                    </>
                  )}
                  {talk.material && (
                    <>
                      <dt>{pick('材料', 'Material')}</dt>
                      <dd>{talk.material}</dd>
                    </>
                  )}
                  {talk.language && (
                    <>
                      <dt>{pick('语言', 'Language')}</dt>
                      <dd>{talk.language}</dd>
                    </>
                  )}
                  {talk.role && (
                    <>
                      <dt>{pick('各自角色', 'Roles')}</dt>
                      <dd>{talk.role}</dd>
                    </>
                  )}
                </dl>
              </div>
            )}
          {talk?.status === 'ready' && review && talk.review_instructions && (
            <div className={styles.reportCriteria}>
              <strong>
                {pick('报告评价维度与标准', 'Report evaluation criteria')}
              </strong>
              <p>{talk.review_instructions}</p>
            </div>
          )}
          {talk?.voice_available === false && (
            <p role="status">
              {pick(
                '可以预览安排，语音服务尚未配置。',
                'Preview is available. Voice service is not configured.',
              )}
            </p>
          )}
          <footer>
            <button
              className={styles.primary}
              disabled={
                busy ||
                (talk?.status === 'ready'
                  ? !goal.trim() && !talk.voice_available
                  : !goal.trim())
              }
              onClick={() =>
                run(talk?.status === 'ready' && !goal.trim() ? join : prepare)
              }
            >
              {busy
                ? pick('请稍候…', 'Please wait…')
                : talk && (goal.trim() || talk.status === 'clarify')
                  ? pick('更新安排', 'Update plan')
                  : talk?.status === 'ready'
                    ? pick('开始对谈', 'Start call')
                    : pick('预览安排', 'Preview')}
            </button>
          </footer>
        </>
      )}
      {!active && error && <p role="alert">{error}</p>}
    </dialog>,
    document.body,
  );
}
