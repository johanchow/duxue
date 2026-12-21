// The SDK mutates the microphone before it checks whether it can send the command.
export function watchTurnControls(
  sdk: { on(event: 'agentDataChannelAvailable', fn: () => void): unknown },
  isCurrent: () => boolean,
  onReady: () => void,
) {
  sdk.on('agentDataChannelAvailable', () => {
    if (isCurrent()) onReady();
  });
}

// Hidden tabs may still be in a call. Only page exit or unmount releases it.
export function bindCallExit(page: EventTarget, release: () => void) {
  let released = false;
  const close = () => {
    if (released) return;
    released = true;
    release();
  };
  page.addEventListener('pagehide', close);
  return () => {
    page.removeEventListener('pagehide', close);
    close();
  };
}
