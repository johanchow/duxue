import { api } from '../api';
import { parseBlock } from './artifact-block';
import type { Data } from './resources';

export async function readArtifact(path: string, version?: number): Promise<Data> {
  const snapshot = await api(version ? path + '?version=' + version : path);
  if (!snapshot || typeof snapshot !== 'object') throw new Error('教学资源数据无效');
  return Array.isArray(snapshot.blocks)
    ? { ...snapshot, blocks: snapshot.blocks.map(parseBlock) }
    : snapshot;
}
