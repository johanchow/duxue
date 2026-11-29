import { isIP } from 'node:net';

// The edge proxy must overwrite X-Real-IP. Never trust browser-supplied forwarding chains.
export function clientAddress(
  peer: string | undefined,
  edgeHeader: string | string[] | undefined,
  trustedPeer?: string,
) {
  if (!peer || !isIP(peer)) return undefined;
  if (
    peer === trustedPeer &&
    typeof edgeHeader === 'string' &&
    isIP(edgeHeader)
  )
    return edgeHeader;
  return peer;
}
