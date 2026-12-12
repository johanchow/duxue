const CHAT_PATH_RE = /^\/chat\/([^/?#]+)\/?$/;

export function parseChatThreadId(pathname: string): string {
  const match = CHAT_PATH_RE.exec(pathname.trim());
  if (!match) return '';
  try {
    return decodeURIComponent(match[1]).trim();
  } catch {
    return '';
  }
}

export function chatPathFor(threadId: string): string {
  const id = threadId.trim();
  return id ? `/chat/${encodeURIComponent(id)}` : '/';
}
