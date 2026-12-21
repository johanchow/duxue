import type Engine from 'aliyun-auikit-aicall';

export type AudioCheck = 'off' | 'normal' | 'raw';

export function captureOptions(mode: AudioCheck) {
  if (mode !== 'raw') return;
  return {
    rtcEngineConfig: {
      useSysEchoCancellation: false,
      useSysNoiseSuppression: false,
      useSysAutoGainControl: false,
    },
  };
}

// Development only. Never log the SDK payload, captions, device IDs or credentials.
export function traceAudio(
  sdk: Engine,
  write: (data: object) => void = (data) =>
    console.info('[LiveTalk]', JSON.stringify(data)),
) {
  const rtc = sdk.getRTCInstance;
  const start = performance.now();
  let disposed = false;
  function log(event: string, values: object = {}) {
    if (!disposed) write({ ms: Math.round(performance.now() - start), event, ...values });
  }
  sdk.on('agentStateChanged', (state) => log('state', { state }));
  sdk.on('agentSubtitleNotify', ({ end }) => log('subtitle', { end }));
  sdk.on('errorOccurred', (code) => log('error', { code }));
  sdk.on('autoPlayFailed', () => log('blocked'));
  sdk.on('audioSubscribed', () => log('subscribed'));
  sdk.on('localAudioMuteResult', ({ success, isMute }) => log('mute', { success, isMute }));
  sdk.on('agentDataChannelAvailable', () => log('channel'));
  sdk.on('pushToTalkChanged', (enabled) => log('manual', { enabled }));
  let micPeak = 0;
  let aiPeak = 0;
  sdk.on('speakingVolumeChanged', (id, level) => {
    if (!id || id === sdk.userId) micPeak = Math.max(micPeak, level);
    else if (id === sdk.agentInfo?.userId) aiPeak = Math.max(aiPeak, level);
  });
  rtc?.on('rtcLocalAudioStats', (rows) => {
    for (const { stats } of rows) log('up', { bytes: stats?.bytesSent });
  });
  rtc?.on('rtcRemoteAudioStats', (rows) => {
    for (const { stats } of rows) log('down', {
      bytes: stats?.bytesReceived,
      lost: stats?.packetsLost,
      energy: stats?.totalAudioEnergy,
    });
  });
  const timer = setInterval(async () => {
    log('peaks', { micPeak, aiPeak });
    micPeak = aiPeak = 0;
    try {
      const track = await rtc?.getAudioTrack();
      if (!track) return;
      const { echoCancellation, noiseSuppression, autoGainControl } = track.getSettings();
      log('mic', {
        state: track.readyState, enabled: track.enabled, muted: track.muted,
        echoCancellation, noiseSuppression, autoGainControl,
      });
    } catch {
      log('trackUnavailable');
    }
  }, 2000);
  return () => {
    disposed = true;
    clearInterval(timer);
  };
}
