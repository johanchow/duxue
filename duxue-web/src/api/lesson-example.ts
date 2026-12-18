// Fixed, reviewed export from the same offline assembly used by the workbench.
// Serve as plain text. It must only be executed by the sandboxed MathStage host.
export type LessonExample = 'pyramid' | 'seasons';

export async function lessonExample(example: LessonExample, signal: AbortSignal) {
  const response = await fetch(`/examples/${example}.txt`, { signal, credentials: 'omit' });
  if (!response.ok) throw new Error('Lesson unavailable');
  return response.text();
}
