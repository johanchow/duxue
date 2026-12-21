import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useI18n } from '../../i18n';
import type { Sound } from './callAudio';
import s from './Meeting.module.css';

const icons = {
  mic: 'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3 M9 22h6',
  mute: 'M3 3l18 18 M9 5a3 3 0 0 1 6 0v6 M9 9v3a3 3 0 0 0 4.5 2.6 M5 10v2a7 7 0 0 0 11 5.7 M19 10v2l-.4 2 M12 19v3 M9 22h6',
  caption:
    'M5 4h14q3 0 3 3v10q0 3-3 3H5q-3 0-3-3V7q0-3 3-3 M6 10h6m4 0h2 M6 14h2m4 0h6',
  end: 'M3 17Q1 17 1 15l.4-3Q2 8 12 8t10.6 4l.4 3q0 2-2 2l-4-1-1-4a18 18 0 0 0-8 0l-1 4Z',
  chat: 'M5 4h14q2 0 2 2v10q0 2-2 2h-9l-5 4v-4q-2 0-2-2V6q0-2 2-2 M7 9h10 M7 13h6',
  send: 'M12 20V4m-7 7 7-7 7 7',
  sound: 'M3 9h4l5-5v16l-5-5H3z M16 8q4 4 0 8 M19 5q7 7 0 14',
  wave: 'M3 10v4 M8 6v12 M13 3v18 M18 7v10 M22 11v2',
  hand: 'M6 12V5a1.5 1.5 0 0 1 3 0v6-8a1.5 1.5 0 0 1 3 0v8-7a1.5 1.5 0 0 1 3 0v7-5a1.5 1.5 0 0 1 3 0v9a7 7 0 0 1-13 4l-3-6q0-3 2-2l3 4',
};
function Icon({ name }: { name: keyof typeof icons }) {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={icons[name]} />
    </svg>
  );
}

function Avatar() {
  return (
    <svg viewBox="0 0 180 180" aria-hidden="true">
      <defs>
        <linearGradient id="callFace" x2=".4" y2="1">
          <stop stopColor="#fff" />
          <stop offset="1" stopColor="#a4e1d9" />
        </linearGradient>
        <linearGradient id="callScreen" x2=".3" y2="1">
          <stop stopColor="#20475a" />
          <stop offset="1" stopColor="#0d2536" />
        </linearGradient>
      </defs>
      <path d="M90 56V37" stroke="#b9f6e4" strokeWidth="6" />
      <circle cx="90" cy="32" r="8" fill="#6dffd7" />
      <rect x="20" y="82" width="140" height="31" rx="13" fill="#82dfce" />
      <rect
        x="30"
        y="50"
        width="120"
        height="94"
        rx="44"
        fill="url(#callFace)"
      />
      <rect
        x="42"
        y="65"
        width="96"
        height="65"
        rx="30"
        fill="url(#callScreen)"
      />
      <path
        d="M68 89v12 M112 89v12"
        stroke="#8efee0"
        strokeLinecap="round"
        strokeWidth="9"
      />
      <path
        d="M82 110q8 7 16 0"
        fill="none"
        stroke="#8efee0"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}

function Clock() {
  const [start] = useState(Date.now);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const t = setInterval(
      () => setElapsed(Math.floor((Date.now() - start) / 1000)),
      1000,
    );
    return () => clearInterval(t);
  }, [start]);
  return (
    <time>
      {[Math.floor(elapsed / 60), elapsed % 60]
        .map((n) => String(n).padStart(2, '0'))
        .join(':')}
    </time>
  );
}

type Props = {
  notes: { id: string; mine: boolean; content: string }[];
  goal: string;
  sound: Sound;
  ai: boolean;
  me: boolean;
  thinking: boolean;
  heard: boolean;
  muted: boolean;
  speechRate: number;
  manual: boolean;
  speaking: boolean;
  changing: boolean;
  ready: boolean;
  busy: boolean;
  caption: string;
  error: string;
  aiFirst: boolean;
  onMute: () => void;
  onSpeechRate: (rate: number) => void;
  onEnd: () => void;
  onResume: () => void;
  onMode: () => void;
  onTurn: () => void;
  send: (text: string) => Promise<boolean>;
  devices: MediaDeviceInfo[];
  onDevice: (id: string) => void;
};

export function Meeting(p: Props) {
  const { pick } = useI18n();
  const [draft, setDraft] = useState('');
  const [captions, setCaptions] = useState(false);
  const [audio, setAudio] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [p.notes]);
  useEffect(() => {
    const t = setTimeout(() => setWaiting(true), 9500);
    return () => clearTimeout(t);
  }, []);
  const off = p.muted || (p.manual && !p.speaking);
  const local = p.me && !off;
  const blocked = p.sound === 'blocked';
  const waitingAudio = p.sound === 'waiting' || p.sound === 'missing';
  const status = blocked
    ? pick('需要允许播放', 'Playback blocked')
    : p.sound === 'missing'
      ? pick('未收到 AI 音轨', 'No audio track')
      : waitingAudio
        ? pick('正在连接语音…', 'Connecting audio…')
        : p.ai
          ? pick('正在说话', 'Speaking')
          : p.thinking
            ? pick('正在思考', 'Thinking')
            : p.manual && !p.speaking
              ? pick('等待你开始发言', 'Waiting for your turn')
              : p.muted
                ? pick('麦克风已静音', 'Microphone muted')
                : local
                  ? pick('正在听你说', 'Listening')
                  : pick('正在聆听', 'Listening');
  function tool(
    icon: keyof typeof icons,
    label: string,
    action: () => void,
    pressed?: boolean,
    disabled = false,
    extra?: ReactNode,
  ) {
    return (
      <button
        type="button"
        aria-pressed={pressed}
        disabled={disabled}
        onClick={action}
      >
        <Icon name={icon} />
        {label}
        {extra}
      </button>
    );
  }
  async function submit(text: string) {
    if (
      !p.busy &&
      !p.speaking &&
      text.trim() &&
      (await p.send(text.trim())) &&
      text === draft
    )
      setDraft('');
  }
  return (
    <div className={s.room}>
      <main className={s.stage}>
        <div className={s.top}>
          <Icon name="wave" />
          <strong>{pick('实时对谈', 'Live conversation')}</strong>
          <span className={s.topic}>{p.goal}</span>
          <span className={s.time}>
            <i data-alert={blocked || waitingAudio} />
            <Clock />
          </span>
          <button
            type="button"
            aria-expanded={audio}
            onClick={() => setAudio(!audio)}
            style={{
              background: audio ? 'rgba(255,255,255,0.18)' : 'rgba(255,255,255,0.08)',
              padding: '6px 10px',
              fontSize: 13,
            }}
          >
            <Icon name="sound" />
            {pick('更多', 'More')}
          </button>
        </div>
        <div className={s.scene}>
          <div className={s.center}>
            <div className={s.avatar} data-speaking={p.ai && !blocked}>
              <Avatar />
            </div>
            <h2>{pick('读学 AI', 'Duxue AI')}</h2>
            <div className={s.status} role="status">
              {status}
            </div>
            {(blocked || p.sound === 'missing') && (
              <button className={s.recover} onClick={p.onResume}>
                <Icon name="sound" />
                {blocked
                  ? pick('点击恢复声音', 'Enable sound')
                  : pick('重新订阅语音', 'Retry audio')}
              </button>
            )}
          </div>
          {captions && p.caption && (
            <div className={s.caption}>{p.caption}</div>
          )}
          <div className={s.self} data-speaking={local}>
            <Icon name={off ? 'mute' : 'mic'} />
            {pick('我', 'Me')}
            <span className={s.meter}>
              {[0, 1, 2, 3, 4].map((i) => (
                <i key={i} />
              ))}
            </span>
          </div>
          {p.error && (
            <div role="alert" className={s.warning}>
              {p.error}
            </div>
          )}
          {audio && (
            <div className={s.audio}>
              <strong>{pick('通话设置', 'Call settings')}</strong>
              <label>
                <input
                  type="checkbox"
                  checked={captions}
                  onChange={() => setCaptions(!captions)}
                />
                {pick('显示临时字幕', 'Show captions')}
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={p.manual}
                  disabled={!p.ready || p.muted || p.busy || p.changing || p.speaking}
                  onChange={p.onMode}
                />
                {p.changing
                  ? pick('切换发言模式中…', 'Switching turn mode…')
                  : pick('手动发言模式（长演讲防抢话）', 'Manual turn mode (push-to-talk)')}
              </label>
              <label>
                {pick('麦克风', 'Microphone')}
                <select
                  aria-label={pick('麦克风', 'Microphone')}
                  onChange={(e) => p.onDevice(e.target.value)}
                >
                  {p.devices.map((d, i) => (
                    <option key={d.deviceId} value={d.deviceId}>
                      {d.label || 'Mic ' + (i + 1)}
                    </option>
                  ))}
                </select>
              </label>
              <span>
                {off
                  ? pick('麦克风已关闭', 'Muted')
                  : local
                    ? pick('检测到声音', 'Audio detected')
                    : pick(
                        '请说话，观察左下角音量',
                        'Speak and check the level meter',
                      )}
              </span>
              <button onClick={p.onResume}>
                {pick('恢复 AI 声音', 'Resume AI audio')}
              </button>
              <button onClick={() => setAudio(false)}>
                {pick('完成', 'Done')}
              </button>
            </div>
          )}
        </div>
        <div className={s.controls}>
          <div className={s.mic} data-speaking={local}>
            {tool(
              p.muted ? 'mute' : 'mic',
              p.muted ? pick('取消静音', 'Unmute') : pick('麦克风静音', 'Mute'),
              p.onMute,
              p.muted,
              p.busy || p.changing || (p.manual && !p.speaking),
            )}
          </div>
          <label aria-label={pick('语速', 'Speech rate')}>
            <select
              aria-label={pick('语速', 'Speech rate')}
              value={p.speechRate}
              disabled={!p.ready || p.busy}
              onChange={(e) => p.onSpeechRate(Number(e.target.value))}
              style={{
                background: 'rgba(255,255,255,0.12)',
                color: '#f5f8fc',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 10,
                padding: '7px 10px',
                font: 'inherit',
                cursor: 'pointer',
              }}
            >
              <option value={0.75} style={{ color: '#111' }}>
                0.75x
              </option>
              <option value={0.9} style={{ color: '#111' }}>
                0.9x
              </option>
              <option value={1.0} style={{ color: '#111' }}>
                1.0x
              </option>
              <option value={1.15} style={{ color: '#111' }}>
                1.15x
              </option>
              <option value={1.3} style={{ color: '#111' }}>
                1.3x
              </option>
            </select>
          </label>
          {p.manual && (
            <button
              className={s.turn}
              disabled={p.busy || p.changing || p.muted}
              onClick={p.onTurn}
            >
              {p.speaking
                ? pick('我讲完了', 'Finish turn')
                : pick('开始发言', 'Begin turn')}
            </button>
          )}
          <button className={s.end} onClick={p.onEnd}>
            <Icon name="end" />
            {pick('结束对谈', 'End')}
          </button>
        </div>
      </main>
      <aside className={s.board}>
        <div className={s.heading}>
          <Icon name="chat" />
          {pick('对话面板', 'Conversation board')}
        </div>
        <div ref={list} className={s.messages} role="log" aria-live="polite">
          {!p.notes.length && (
            <div className={s.empty}>
              <Icon name="chat" />
              <strong>{pick('共享对谈重点', 'Share key points')}</strong>
              <p>
                {pick(
                  'AI 写下的要点和你发送的文字会留在这里。',
                  'Key points and messages appear here.',
                )}
              </p>
            </div>
          )}
          {p.notes.map((n) => (
            <article key={n.id} data-mine={n.mine}>
              <b>{n.mine ? pick('我', 'Me') : pick('读学 AI', 'Duxue AI')}</b>
              <div>{n.content}</div>
            </article>
          ))}
        </div>
        {!p.heard && !p.notes.length && (!p.aiFirst || waiting) && !p.ai && (
          <div className={s.prompt}>
            {waiting && !off && (
              <span>
                {pick(
                  '还没检测到你的声音。可在「声音」中切换麦克风。',
                  'No input detected. Check your microphone in Audio.',
                )}
              </span>
            )}
            <button
              disabled={p.busy || p.speaking}
              onClick={() =>
                void submit(
                  pick(
                    '请你先开口，开始这次对谈。',
                    'Please start the conversation.',
                  ),
                )
              }
            >
              {pick('请 AI 先说', 'Ask AI to start')}
            </button>
          </div>
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submit(draft);
          }}
        >
          <textarea
            rows={2}
            maxLength={1500}
            placeholder={pick(
              '发给 AI，补充问题或材料…',
              'Send a message to AI…',
            )}
            value={draft}
            disabled={p.busy}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === 'Enter' &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void submit(draft);
              }
            }}
          />
          <div>
            <span>{pick('文字也会参与对谈', 'AI can respond to text')}</span>
            <button
              aria-label={pick('发送', 'Send')}
              disabled={p.busy || p.speaking || !draft.trim()}
            >
              <Icon name="send" />
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
