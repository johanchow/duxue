import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type Engine from 'aliyun-auikit-aicall';
import { talkApi, type Talk, type TalkReport } from '../../api/live-talk';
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
  const [answer, setAnswer] = useState('');
  const [minutes, setMinutes] = useState(15);
  const [speechRate, setSpeechRate] = useState(1.0);
  const [background, setBackground] = useState('');
  const [context, setContext] = useState(false);
  const [reports, setReports] = useState<TalkReport[]>();
  const [saved, setSaved] = useState<string[]>([]);
  const [review, setReview] = useState(false);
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
    if (
      !ended ||
      !talk ||
      !['pending', 'processing'].includes(talk.review_status)
    )
      return;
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
    const next =
      talk && answer.trim()
        ? await api.answer(talk, answer.trim())
        : await api.prepare(
            goal,
            review,
            minutes,
            background,
            context,
            speechRate,
          );
    setTalk(next);
    setAnswer('');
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
      callTimer.current = setTimeout(() => void finish(), minutes * 60000);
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
              await engine.current?.mute(!muted);
              setMuted(!muted);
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
            placeholder={pick(
              '比如，你来扮演面试官，围绕项目经历追问。',
              'For example, interview me about a recent project.',
            )}
            onChange={(e) => {
              setGoal(e.target.value);
              setAnswer('');
              setTalk(undefined);
            }}
          />
          <details>
            <summary>
              {pick('时长、语速与背景材料', 'Duration, speed and background')} ·{' '}
              {minutes} {pick('分钟', 'min')} · {speechRate}x
            </summary>
            <label>
              {pick('时长上限（分钟）', 'Time limit (minutes)')}
              <select
                disabled={busy}
                value={minutes}
                onChange={(e) => {
                  setMinutes(Number(e.target.value));
                  setTalk(undefined);
                  setAnswer('');
                }}
              >
                {Array.from({ length: 15 }, (_, i) => (
                  <option key={i} value={i + 1}>
                    {i + 1}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {pick('AI 语速', 'AI speech rate')}
              <select
                disabled={busy}
                value={speechRate}
                onChange={(e) => {
                  setSpeechRate(Number(e.target.value));
                  setTalk(undefined);
                  setAnswer('');
                }}
              >
                <option value={0.75}>{pick('0.75x（很慢）', '0.75x (Very slow)')}</option>
                <option value={0.9}>{pick('0.9x（较慢）', '0.9x (Slow)')}</option>
                <option value={1.0}>{pick('1.0x（正常）', '1.0x (Normal)')}</option>
                <option value={1.15}>{pick('1.15x（较快）', '1.15x (Fast)')}</option>
                <option value={1.3}>{pick('1.3x（快速）', '1.3x (Very fast)')}</option>
              </select>
            </label>
            <textarea
              maxLength={8000}
              disabled={busy}
              value={background}
              rows={3}
              placeholder={pick(
                '可粘贴简历、讲稿或其他背景材料',
                'Paste relevant background here',
              )}
              onChange={(e) => {
                setBackground(e.target.value);
                setTalk(undefined);
                setAnswer('');
              }}
            />
            <label>
              <input
                type="checkbox"
                disabled={busy}
                checked={context}
                onChange={(e) => {
                  setContext(e.target.checked);
                  setTalk(undefined);
                  setAnswer('');
                }}
              />
              {pick(
                '参考本对话中我最近的 4 条文字输入',
                'Use my last four text inputs in this chat',
              )}
            </label>
          </details>
          {talk?.status === 'ready' && (talk.language || talk.role) && (
            <p>
              {talk.language
                ? `${pick('语言', 'Language')}：${talk.language}`
                : ''}
              {talk.language && talk.role ? ' · ' : ''}
              {talk.role ? `${pick('扮演角色', 'Role')}：${talk.role}` : ''}
            </p>
          )}
          <p aria-live="polite">{talk?.preview}</p>
          {talk && ['clarify', 'ready'].includes(talk.status) && (
            <textarea
              value={answer}
              disabled={busy}
              rows={2}
              maxLength={2000}
              placeholder={
                talk.status === 'clarify'
                  ? pick('回答上面的问题', 'Answer the question')
                  : pick('补充或调整安排（可选）', 'Adjust the plan (optional)')
              }
              onChange={(e) => setAnswer(e.target.value)}
            />
          )}

          {talk?.status === 'ready' && (
            <p>
              {pick(
                '目前会自动判断发言结束，长时间停顿时 AI 可能提前回应。',
                'Long pauses may trigger a response before you finish.',
              )}
            </p>
          )}
          {talk?.voice_available === false && (
            <p role="status">
              {pick(
                '可以预览安排，语音服务尚未配置。',
                'Preview is available. Voice service is not configured.',
              )}
            </p>
          )}
          <label>
            <input
              type="checkbox"
              checked={review}
              disabled={busy}
              onChange={(e) => {
                setReview(e.target.checked);
                setAnswer('');
                setTalk(undefined);
              }}
            />
            {pick('根据对谈转写生成复盘', 'Review the transcript afterwards')}
          </label>
          <p>
            {pick(
              '最多 15 分钟。语音由阿里云实时处理，不录音。文字发言保存在本次对话中，开启复盘后会保存转写。',
              'Up to 15 minutes. Alibaba Cloud processes audio live without recording. Text is saved, and review also saves the transcript.',
            )}
          </p>
          <details
            onToggle={(e) => {
              if (e.currentTarget.open && !reports)
                void run(async () => setReports(await api.reports()));
            }}
          >
            <summary>
              {pick('本对话的复盘报告', 'Reports in this chat')}
            </summary>
            <p>
              {pick(
                '临时报告保留 7 天，保存后可在本对话中回看。',
                'Temporary reports expire after seven days. Save to keep them in this chat.',
              )}
            </p>
            {reports?.length === 0 && (
              <p>{pick('暂无报告', 'No reports yet')}</p>
            )}
            {reports?.map((item) => (
              <details key={item.session_id}>
                <summary>{item.title}</summary>
                <p style={{ whiteSpace: 'pre-wrap' }}>{item.feedback}</p>
                {!item.saved && saveButton(item.session_id)}
              </details>
            ))}
          </details>
          <footer>
            <button
              className={styles.primary}
              disabled={
                busy ||
                !goal.trim() ||
                (talk?.status === 'clarify' && !answer.trim()) ||
                (talk?.status === 'ready' &&
                  !answer.trim() &&
                  !talk.voice_available)
              }
              onClick={() =>
                run(talk?.status === 'ready' && !answer.trim() ? join : prepare)
              }
            >
              {busy
                ? pick('请稍候…', 'Please wait…')
                : talk && (answer.trim() || talk.status === 'clarify')
                  ? pick('补充安排', 'Update plan')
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
