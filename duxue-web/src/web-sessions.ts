import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

export type TokenPair = { access_token: string; refresh_token: string };
type Session = { pair: TokenPair; expires: number; refreshing?: Promise<void> };
const sessionId = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;

class SessionStore {
  private readonly active = new Map<string, Session>();

  constructor(private readonly directory?: string) {}

  get(id: string): Session | undefined {
    if (!sessionId.test(id)) return;
    let session = this.active.get(id);
    if (!session && this.directory) {
      try {
        session = JSON.parse(readFileSync(join(this.directory, id), 'utf8')) as Session;
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
      }
    }
    if (session && session.expires <= Date.now()) {
      this.delete(id);
      return;
    }
    if (session) this.active.set(id, session);
    return session;
  }

  set(id: string, session: Session) {
    if (this.directory) {
      mkdirSync(this.directory, { recursive: true, mode: 0o700 });
      const destination = join(this.directory, id);
      const temporary = destination + '.' + randomUUID();
      try {
        writeFileSync(temporary, JSON.stringify({ pair: session.pair, expires: session.expires }), {
          mode: 0o600, flag: 'wx',
        });
        renameSync(temporary, destination);
      } finally {
        rmSync(temporary, { force: true });
      }
    }
    this.active.set(id, session);
  }

  delete(id: string) {
    if (!sessionId.test(id)) return;
    if (this.directory) rmSync(join(this.directory, id), { force: true });
    this.active.delete(id);
  }

  pruneExpired() {
    const stored = this.directory && existsSync(this.directory) ? readdirSync(this.directory) : [];
    for (const id of new Set([...this.active.keys(), ...stored])) this.get(id);
  }
}

const shared = globalThis as typeof globalThis & { guardianWebSessionStores?: Map<string, SessionStore> };
const stores = (shared.guardianWebSessionStores ??= new Map());

export function sessionStore(directory?: string) {
  const key = directory || '';
  const existing = stores.get(key);
  if (existing) return existing;
  const store = new SessionStore(directory);
  stores.set(key, store);
  return store;
}
