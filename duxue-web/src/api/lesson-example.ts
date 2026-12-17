// Fixed, reviewed export from the same offline assembly used by the workbench.
// Serve as plain text. It must only be executed by the sandboxed MathStage host.
export async function lessonExample(signal: AbortSignal) {
  const response = await fetch('/examples/pyramid.txt', { signal, credentials: 'omit' });
  if (!response.ok) throw new Error('Lesson unavailable');
  return response.text();
}
