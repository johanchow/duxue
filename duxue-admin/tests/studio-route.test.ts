import assert from 'node:assert/strict';
import test from 'node:test';
import { studioRoute } from '../src/lib/studio-route';

test('list and detail URLs stay distinct and support deep links', () => {
  assert.equal(studioRoute('/').tab, 'tools');
  assert.equal(studioRoute('/audit').tab, 'missing');
  assert.deepEqual(studioRoute('/releases/version-id'), {
    tab: 'release-detail',
    id: 'version-id',
  });
  assert.equal(studioRoute('/workflows').tab, 'missing');
  assert.deepEqual(studioRoute('/workflows/tutoring-vet'), {
    tab: 'flow-detail',
    id: 'tutoring-vet',
  });
  assert.deepEqual(
    studioRoute('/workflows/tutoring/nodes/tutoring.model_loop'),
    {
      tab: 'flow-node-detail',
      id: 'tutoring',
      nodeId: 'tutoring.model_loop',
    },
  );
  assert.deepEqual(studioRoute('/components'), { tab: 'agents', id: undefined });
  assert.deepEqual(studioRoute('/components/tutoring.turn'), {
    tab: 'agent-detail',
    id: 'tutoring.turn',
  });
  assert.equal(studioRoute('/agents').tab, 'missing');
  assert.deepEqual(studioRoute('/drafts/draft-id'), {
    tab: 'config',
    id: 'draft-id',
  });
  assert.equal(studioRoute('/components/id/unexpected').tab, 'missing');
  assert.equal(studioRoute('/unknown').tab, 'missing');
});

test('runtime tool links are distinct from editable agent components', () => {
  assert.equal(studioRoute('/tools').tab, 'tools');
  assert.deepEqual(studioRoute('/tools/problem.solve_and_verify'), {
    tab: 'tool-detail', id: 'problem.solve_and_verify',
  });
});
