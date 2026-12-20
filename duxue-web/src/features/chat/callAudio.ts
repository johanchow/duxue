import type Engine from 'aliyun-auikit-aicall';

export type Sound =
  | 'waiting'
  | 'missing'
  | 'subscribed'
  | 'playing'
  | 'blocked';
export type Speaker = 'me' | 'ai';

// Joining ARTC, subscribing to the agent and playing its audio are distinct steps.
export function watchAudio(
  rtc: Engine,
  update: (state: Sound) => void,
  voice: (speaker: Speaker) => void,
) {
  let disposed = false;
  let element: HTMLAudioElement | undefined;
  let uid = '';
  let state: Sound = 'waiting';
  function change(next: Sound) {
    if (disposed) return;
    state = next;
    update(next);
  }
  change('waiting');
  const playing = () => change('playing');
  const blocked = () => change('blocked');
  function detach() {
    element?.removeEventListener('playing', playing);
    element?.removeEventListener('pause', blocked);
  }
  function check() {
    if (
      element &&
      !element.paused &&
      !element.muted &&
      element.volume > 0 &&
      element.readyState >= 2
    )
      playing();
  }
  rtc.on('audioSubscribed', (id, audio) => {
    if (disposed) return;
    detach();
    uid = id;
    element = audio;
    element?.addEventListener('playing', playing);
    element?.addEventListener('pause', blocked);
    if (state !== 'blocked') change('subscribed');
    check();
  });
  rtc.on('autoPlayFailed', blocked);
  rtc.on('speakingVolumeChanged', (id, volume) => {
    if (disposed || volume < 5) return;
    // ARTC uses an empty id for local capture on Web; use a higher floor so room noise stays quiet.
    if (!id || id === rtc.userId) {
      if (volume >= 20) voice('me');
    } else if (id === uid || id === rtc.agentInfo?.userId) {
      voice('ai');
    }
  });
  let timeout: ReturnType<typeof setTimeout>;
  function joined() {
    clearTimeout(timeout);
    timeout = setTimeout(() => {
      if (state === 'waiting') change('missing');
      if (state === 'subscribed' && element?.paused) blocked();
    }, 10000);
  }
  async function resume() {
    if (disposed) return;
    const id = uid || rtc.agentInfo?.userId;
    const engine = rtc.getRTCInstance;
    try {
      if (state === 'missing' && id)
        engine?.subscribeRemoteAudioStream(id, true);
      const audio =
        element || (id ? engine?.getUserInfo(id)?.audioElement : undefined);
      if (audio) {
        audio.muted = false;
        audio.volume = 1;
        // Invoke play synchronously inside the user's click, before any await.
        await audio.play();
        if (!audio.paused) playing();
      } else if (id) {
        engine?.resumeRemoteAudioStream(id);
        joined();
      }
    } catch {
      blocked();
    }
  }
  return {
    joined,
    resume,
    dispose() {
      disposed = true;
      clearTimeout(timeout);
      detach();
    },
  };
}
