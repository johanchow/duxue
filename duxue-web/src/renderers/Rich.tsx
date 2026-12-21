'use client';

import { useState, type ReactNode } from 'react';
import remarkGfm from 'remark-gfm';
import 'katex/contrib/mhchem';
import Markdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';

const MAX_CACHE = 64;
const audioCache = new Map<string, string>();
let activeAudio: HTMLAudioElement | null = null;

const PHONEME_BANKS = new Set(['ipa', 'pinyin', 'phonics']);
const PHONEME_ID_RE = /^[a-z0-9_]{1,24}$/;

function parsePhonemeHref(href?: string): { bank: string; id: string } | null {
  if (!href || !href.startsWith('phoneme:')) return null;
  const parts = href.slice('phoneme:'.length).split(':');
  if (parts.length !== 2) return null;
  const [bank, id] = parts.map((s) => s.trim());
  if (!PHONEME_BANKS.has(bank) || !PHONEME_ID_RE.test(id)) return null;
  return { bank, id };
}

function parseSpeakHref(href?: string): { locale: string; text: string } | null {
  if (!href || !href.startsWith('speak:')) return null;
  const rest = href.slice('speak:'.length);
  const sep = rest.indexOf(':');
  if (sep < 0) {
    const locale = rest.trim() || 'en-US';
    return { locale, text: '' };
  }
  const locale = rest.slice(0, sep).trim() || 'en-US';
  const raw = rest.slice(sep + 1);
  try {
    return { locale, text: decodeURIComponent(raw).trim() };
  } catch {
    return { locale, text: raw.trim() };
  }
}

function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  if (node && typeof node === 'object' && 'props' in node) {
    const props = (node as { props?: { children?: ReactNode } }).props;
    return textOf(props?.children);
  }
  return '';
}

function fallbackSpeech(text: string, locale: string) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = locale;
    utter.rate = 0.9;
    window.speechSynthesis.speak(utter);
  } catch {
    // Ignore browser speech synthesis failures
  }
}

function SpeakChip({
  locale,
  speakText,
  children,
}: {
  locale: string;
  speakText: string;
  children: ReactNode;
}) {
  const [busy, setBusy] = useState(false);

  async function play() {
    const text = (speakText || textOf(children)).trim();
    if (!text) return;
    if (activeAudio) {
      activeAudio.pause();
      activeAudio = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    const key = `${locale}|${text}`;
    const cached = audioCache.get(key);
    if (cached) {
      const audio = new Audio(cached);
      activeAudio = audio;
      void audio.play().catch(() => fallbackSpeech(text, locale));
      return;
    }
    setBusy(true);
    try {
      const res = await fetch('/api/guardian/experience/speech/speak', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, locale, rate: 0.9 }),
      });
      if (!res.ok) throw new Error('tts_failed');
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      if (audioCache.size >= MAX_CACHE) {
        const oldest = audioCache.keys().next().value;
        if (oldest) {
          URL.revokeObjectURL(audioCache.get(oldest)!);
          audioCache.delete(oldest);
        }
      }
      audioCache.set(key, url);
      const audio = new Audio(url);
      activeAudio = audio;
      await audio.play();
    } catch {
      fallbackSpeech(text, locale);
    } finally {
      setBusy(false);
    }
  }

  return (
    <button
      type="button"
      className={busy ? 'speak-chip speak-chip-loading' : 'speak-chip'}
      onClick={() => void play()}
      title={`点击朗读：${speakText || textOf(children)}`}
      aria-label={`朗读 ${speakText || textOf(children)}`}
    >
      <span className="speak-chip-icon" aria-hidden="true">🔊</span>
      <span>{children}</span>
    </button>
  );
}

function PhonemeChip({
  bank,
  id,
  children,
}: {
  bank: string;
  id: string;
  children: ReactNode;
}) {
  const [missing, setMissing] = useState(false);

  async function play() {
    if (activeAudio) {
      activeAudio.pause();
      activeAudio = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    const url = `/audio/phonemes/${bank}/${id}.mp3`;
    const audio = new Audio(url);
    activeAudio = audio;
    try {
      await audio.play();
      setMissing(false);
    } catch {
      setMissing(true);
    }
  }

  return (
    <button
      type="button"
      className={missing ? 'speak-chip speak-chip-missing' : 'speak-chip'}
      onClick={() => void play()}
      title={missing ? `音频文件待放入：/audio/phonemes/${bank}/${id}.mp3` : `点击听标准音素发音`}
      aria-label={`朗读音素 ${textOf(children)}`}
    >
      <span className="speak-chip-icon" aria-hidden="true">{missing ? '🔇' : '🔊'}</span>
      <span>{children}</span>
    </button>
  );
}

export function Rich({ text }: { text?: string }) {
  const markdown = (text || '')
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, value) => '\n$$\n' + value + '\n$$\n')
    .replace(/\\\(([\s\S]*?)\\\)/g, (_, value) => '$' + value + '$');
  return (
    <div className="rich">
      <Markdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { trust: false }]]}
        urlTransform={(url) =>
          url.startsWith('speak:') || url.startsWith('phoneme:') ? url : ''
        }
        components={{
          img: ({ alt }) => <span>{alt}</span>,
          a: ({ href, children }) => {
            const phoneme = parsePhonemeHref(href);
            if (phoneme) {
              return (
                <PhonemeChip bank={phoneme.bank} id={phoneme.id}>
                  {children}
                </PhonemeChip>
              );
            }
            const parsed = parseSpeakHref(href);
            if (parsed) {
              return (
                <SpeakChip locale={parsed.locale} speakText={parsed.text}>
                  {children}
                </SpeakChip>
              );
            }
            return <span>{children}</span>;
          },
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}
