import { test } from 'node:test';
import assert from 'node:assert/strict';
import { watchTurnControls } from '../src/features/chat/turnControls.ts';

test('RTC join alone cannot enable manual turns, and a stale channel cannot unlock a new call', () => {
  const events = new EventTarget();
  let current = true;
  let ready = false;
  const sdk = {
    on: (name: string, fn: () => void) => events.addEventListener(name, fn),
  };
  watchTurnControls(
    sdk,
    () => current,
    () => {
      ready = true;
    },
  );
  events.dispatchEvent(new Event('agentStarted'));
  assert.equal(ready, false);
  events.dispatchEvent(new Event('agentDataChannelAvailable'));
  assert.equal(ready, true);
  current = false;
  ready = false;
  events.dispatchEvent(new Event('agentDataChannelAvailable'));
  assert.equal(ready, false);
});

test('page exit and unmount release the same call only once, even during join', async () => {
  const { bindCallExit } = await import('../src/features/chat/turnControls.ts');
  const page = new EventTarget();
  let releases = 0;
  const unbind = bindCallExit(page, () => {
    releases++;
  });
  page.dispatchEvent(new Event('visibilitychange'));
  assert.equal(releases, 0);
  page.dispatchEvent(new Event('pagehide'));
  unbind();
  page.dispatchEvent(new Event('pagehide'));
  assert.equal(releases, 1);
});

test('IMS board frames survive split captions and ignore duplicate, interrupted or oversized notes', async () => {
  const { BoardCaptions } = await import(
    '../src/features/chat/boardCaptions.ts'
  );
  const stream = new BoardCaptions();
  assert.deepEqual(stream.read(9, '【板', false), { caption: '' });
  assert.deepEqual(stream.read(9, '书：第一点\n第二点】请看', false), {
    caption: '请看',
    note: '第一点\n第二点',
  });
  assert.deepEqual(stream.read(9, '【板书：第一点\n第二点】', false), {
    caption: '',
  });
  assert.deepEqual(stream.read(10, '【板书：未完成', true), { caption: '' });
  assert.deepEqual(stream.read(11, '说话【示例】', false), {
    caption: '说话【示例】',
  });
  assert.deepEqual(
    stream.read(12, '【板书：' + '字'.repeat(1201) + '】', true),
    { caption: '' },
  );
  assert.deepEqual(stream.read(13, '【板书：同一条】', false), {
    caption: '',
    note: '同一条',
  });
  assert.deepEqual(stream.read(13, '', true), { caption: '' });
});

test('room join does not imply playable audio and a blocked track can recover', async () => {
  const { watchAudio } = await import('../src/features/chat/callAudio.ts');
  const events = new Map<string, Function>();
  const statuses: string[] = [];
  const speakers: string[] = [];
  let blocked = true;
  const audio = Object.assign(new EventTarget(), {
    paused: true,
    muted: false,
    volume: 1,
    async play() {
      if (blocked) throw new Error('NotAllowedError');
      this.paused = false;
      audio.dispatchEvent(new Event('playing'));
    },
  });
  const rtc = {
    on: (key: string, fn: Function) => events.set(key, fn),
    userId: 'local',
    agentInfo: { userId: 'ai' },
  };
  const control = watchAudio(
    rtc as never,
    (s) => statuses.push(s),
    (s) => speakers.push(s),
  );
  assert.equal(statuses.at(-1), 'waiting');
  events.get('audioSubscribed')!('ai', audio);
  events.get('autoPlayFailed')!();
  assert.equal(statuses.at(-1), 'blocked');
  blocked = false;
  await control.resume();
  assert.equal(statuses.at(-1), 'playing');
  for (const [uid, level] of [
    ['', 12],
    ['', 25],
    ['ai', 40],
    ['other', 33],
    ['local', 0],
    ['local', 28],
  ]) {
    events.get('speakingVolumeChanged')!(uid, level);
  }
  assert.deepEqual(speakers, ['me', 'ai', 'me']);
  control.dispose();
  events.get('autoPlayFailed')!();
  assert.equal(statuses.at(-1), 'playing');
});

test('call diagnostics only disable processing in raw mode and omit private data', async () => {
  const { captureOptions, traceAudio } = await import('../src/features/chat/traceAudio.ts');
  assert.equal(captureOptions('off'), undefined);
  assert.equal(captureOptions('normal'), undefined);
  assert.deepEqual(captureOptions('raw')?.rtcEngineConfig, {
    useSysEchoCancellation: false,
    useSysNoiseSuppression: false,
    useSysAutoGainControl: false,
  });
  const handlers = new Map<string, Function>();
  const logs: unknown[] = [];
  const sdk = {
    on: (name: string, fn: Function) => handlers.set(name, fn),
    get getRTCInstance() { return this; },
    getAudioTrack: async () => undefined,
  };
  const cleanup = traceAudio(sdk as never, (data) => logs.push(data));
  handlers.get('agentSubtitleNotify')!({text: 'private', end: true});
  handlers.get('errorOccurred')!(42, 'private');
  handlers.get('rtcRemoteAudioStats')!([{stats: {bytesReceived: 512, token:'private'}}]);
  assert.match(JSON.stringify(logs), /512/);
  assert.match(JSON.stringify(logs), /42/);
  assert.doesNotMatch(JSON.stringify(logs), /private/);
  cleanup();
  const length = logs.length;
  handlers.get('agentStateChanged')!(2);
  assert.equal(logs.length, length);
});
