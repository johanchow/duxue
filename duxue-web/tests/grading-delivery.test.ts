import test from 'node:test';
import assert from 'node:assert/strict';
import { hasPendingDelivery } from '../src/workbench.ts';

test('poll a queued grading message before a report exists and stop at either terminal state', () => {
  for (const grading_status of ['pending', 'running'])
    assert.equal(hasPendingDelivery({ grading_status }), true);
  for (const grading_status of ['ready', 'failed', undefined])
    assert.equal(hasPendingDelivery({ grading_status }), false);
  assert.equal(hasPendingDelivery({
    grading_status: 'ready',
    artifacts: [{ artifact_id: 'other', delivery_status: 'revising' }],
  }), true);
});
