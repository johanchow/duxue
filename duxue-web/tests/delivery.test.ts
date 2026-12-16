import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readDelivery, deliveryPath, type Scope } from '../src/api/delivery.ts';
import {
  buildDeliveryQueueUrl,
  MAX_DELIVERY_QUEUE_ITEMS,
  parseDeliveryQueue,
} from '../src/api/delivery-queue.ts';

test('delivery rejects stale versions, mismatched audiences, editor fields and remote media', () => {
  const target = { id: 'sample', version: 2 };
  const scope: Scope = {
    audience: 'student',
    mode: 'print',
    approved: ['a'.repeat(24)],
    reveal: 0,
  };
  const view = {
    artifact_id: 'sample',
    version: 2,
    policy: 'delivery-1',
    audience: 'student',
    mode: 'print',
    title: '学习材料',
    blocks: [{ kind: 'text', text: 'Public' }],
    delivery_grade: 'ready',
    warnings: [],
    allowed_actions: ['export_pdf'],
  };
  assert.equal(readDelivery(view, target, scope).blocks.length, 1);
  assert.equal(
    deliveryPath(target, scope, 'pdf'),
    'v1/artifacts/sample/versions/2/delivery/export?audience=student&mode=print&approved=' +
      'a'.repeat(24) +
      '&format=pdf',
  );
  for (const bad of [
    { version: 3 },
    { mode: 'study' },
    { artifact_id: 'other' },
    { audience: 'teacher' },
    { policy: 'other' },
    { candidates: [] },
    { blocks: [{ kind: 'teaching_notes' }] },
    { blocks: [{ kind: 'image_asset', data_url: 'https://invalid.example' }] },
  ]) {
    assert.throws(() => readDelivery({ ...view, ...bad }, target, scope));
  }
});

test('delivery queue URL codec round-trips, validates, deduplicates and clamps index', () => {
  const a = '00000000-0000-4000-8000-000000000001';
  const b = '00000000-0000-4000-8000-000000000002';
  const url = buildDeliveryQueueUrl('/chat/t1', '?foo=1', {
    items: [
      { id: a, version: 2 },
      { id: b, version: 1 },
    ],
    index: 1,
  });
  assert.equal(
    url,
    `/chat/t1?foo=1&delivery=${encodeURIComponent(`${a}:2,${b}:1`)}&index=1`,
  );
  const parsed = parseDeliveryQueue(url.slice(url.indexOf('?')));
  assert.deepEqual(parsed, {
    items: [
      { id: a, version: 2 },
      { id: b, version: 1 },
    ],
    index: 1,
  });

  // Clamps out-of-range index and ignores invalid / duplicate tokens
  const noisy = parseDeliveryQueue(
    `?delivery=bad:1,${a}:0,${a}:2,${a}:2,${b}:3&index=99`,
  );
  assert.deepEqual(noisy, {
    items: [
      { id: a, version: 2 },
      { id: b, version: 3 },
    ],
    index: 1,
  });

  // Closing removes delivery & index while preserving unrelated params
  assert.equal(
    buildDeliveryQueueUrl('/chat/t1', `?foo=1&delivery=${a}:2&index=0`),
    '/chat/t1?foo=1',
  );
  assert.equal(parseDeliveryQueue('?delivery=not-a-uuid:1'), undefined);

  // Caps at MAX_DELIVERY_QUEUE_ITEMS
  const many = Array.from(
    { length: MAX_DELIVERY_QUEUE_ITEMS + 3 },
    (_, i) => `00000000-0000-4000-8000-${String(i + 1).padStart(12, '0')}:1`,
  ).join(',');
  assert.equal(
    parseDeliveryQueue(`?delivery=${many}`)?.items.length,
    MAX_DELIVERY_QUEUE_ITEMS,
  );
});

test('only a reviewed stage can be presented and approval never travels in the queue URL', () => {
  const target = { id: '00000000-0000-4000-8000-000000000001', version: 3 };
  const stage = { id: 'b'.repeat(64), html: '<html>stage</html>' };
  const scope: Scope = {
    audience: 'student',
    mode: 'present',
    approved: [],
    reveal: 0,
    stage: stage.id,
  };
  const data = {
    artifact_id: target.id,
    version: 3,
    policy: 'delivery-1',
    audience: 'student',
    mode: 'present',
    title: 'Demo',
    warnings: [],
    blocks: [],
    delivery_grade: 'ready',
    allowed_actions: [],
    stage,
  };
  assert.throws(() =>
    readDelivery(data, target, { ...scope, stage: undefined }),
  );
  assert.throws(() =>
    readDelivery(data, target, { ...scope, stage: 'a'.repeat(64) }),
  );
  assert.equal(readDelivery(data, target, scope).stage?.id, stage.id);
  assert.ok(deliveryPath(target, scope).includes('stage=' + stage.id));
  const url = buildDeliveryQueueUrl(
    '/',
    '?stage=secret&approved=secret&reveal=3',
    { items: [target], index: 0 },
  );
  assert.doesNotMatch(url, /stage=|approved=|reveal=/);
  assert.equal(
    parseDeliveryQueue('?delivery=' + target.id + ':2147483648'),
    undefined,
  );
});
