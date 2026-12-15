export type Target = { id: string; version: number };
export type Scope = {
  audience: 'teacher' | 'student';
  mode: 'prepare' | 'print' | 'study' | 'present';
  approved: string[];
  reveal: number;
};
export type Segment =
  | { kind: 'text'; text: string }
  | { kind: 'image_asset'; data_url: string }
  | { kind: 'write_space' };
export type Delivery = {
  title: string;
  blocks: Segment[];
  candidates?: (Segment & { id: string })[];
  warnings: string[];
  allowed_actions: string[];
  delivery_grade: 'ready' | 'static' | 'blocked';
};

export function deliveryPath(
  target: Target,
  scope: Scope,
  format?: 'pdf' | 'png',
) {
  const params = new URLSearchParams({
    audience: scope.audience,
    mode: scope.mode,
  });
  if (scope.approved.length) params.set('approved', scope.approved.join(','));
  if (scope.reveal) params.set('reveal', String(scope.reveal));
  if (format) params.set('format', format);
  return `v1/artifacts/${target.id}/versions/${target.version}/delivery${format ? '/export' : ''}?${params}`;
}

function valid(b: Segment) {
  return (
    (b.kind === 'text' && typeof b.text === 'string') ||
    (b.kind === 'image_asset' &&
      /^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(b.data_url)) ||
    b.kind === 'write_space'
  );
}

export function readDelivery(
  data: any,
  target: Target,
  scope: Scope,
): Delivery {
  if (
    data.policy !== 'delivery-1' ||
    data.artifact_id !== target.id ||
    data.version !== target.version ||
    data.audience !== scope.audience ||
    data.mode !== scope.mode ||
    typeof data.title !== 'string' ||
    !['ready', 'blocked', 'static'].includes(data.delivery_grade) ||
    !Array.isArray(data.blocks) ||
    !data.blocks.every(valid) ||
    !Array.isArray(data.allowed_actions) ||
    !Array.isArray(data.warnings) ||
    !data.warnings.every((w: unknown) => typeof w === 'string') ||
    (scope.mode === 'prepare'
      ? !Array.isArray(data.candidates) ||
        !data.candidates.every(
          (c: Segment & { id: string }) =>
            valid(c) && /^[a-f0-9]{24}$/.test(c.id),
        )
      : 'candidates' in data)
  )
    throw new Error('Invalid delivery');
  return data;
}
