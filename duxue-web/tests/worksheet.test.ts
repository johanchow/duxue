import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseBlock } from '../src/api/artifact-block.ts';

test('worksheet keeps approved pins and ignores invalid coordinates', () => {
  const mark = {kind: 'grading_item', page: 2, badge_no: 3, mark_anchor: [.3, .5]};
  assert.deepEqual((parseBlock(mark) as Record<string, unknown>).mark_anchor, [.3, .5]);
  assert.equal((parseBlock(mark) as Record<string, unknown>).badge_no, 3);
  for (const invalid of [[0, 2], [null, .1], [1], ['0', '1']]) {
    assert.equal((parseBlock({...mark, mark_anchor: invalid}) as Record<string, unknown>).mark_anchor, undefined);
  }
});
