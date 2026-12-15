import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readDelivery, deliveryPath, type Scope } from '../src/api/delivery.ts';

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
