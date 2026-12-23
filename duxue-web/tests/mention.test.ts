import assert from 'node:assert/strict';
import test from 'node:test';
import { findMentionQuery, stripMentionTrigger } from '../src/features/chat/mention.ts';

test('findMentionQuery detects @ at start or after whitespace and extracts query', () => {
  assert.deepEqual(findMentionQuery('@', 1), { start: 0, end: 1, query: '' });
  assert.deepEqual(findMentionQuery('@立体', 3), { start: 0, end: 3, query: '立体' });
  assert.deepEqual(findMentionQuery('基于 @数学', 6), { start: 3, end: 6, query: '数学' });
  assert.deepEqual(findMentionQuery('第一行\n@几何', 7), { start: 4, end: 7, query: '几何' });
});

test('findMentionQuery ignores email addresses and whitespace after @', () => {
  assert.equal(findMentionQuery('teacher@school.com', 18), null);
  assert.equal(findMentionQuery('a@b', 3), null);
  assert.equal(findMentionQuery('@立体 帮我出题', 8), null);
  assert.equal(findMentionQuery('没有触发符', 5), null);
  assert.equal(findMentionQuery('@立体', 0), null);
});

test('stripMentionTrigger removes only the active @query and preserves surrounding text', () => {
  assert.deepEqual(stripMentionTrigger('@立体', { start: 0, end: 3 }), { text: '', caret: 0 });
  assert.deepEqual(stripMentionTrigger('参考 @立体 再出两题', { start: 3, end: 6 }), {
    text: '参考  再出两题',
    caret: 3,
  });
  assert.deepEqual(stripMentionTrigger('参考 @', { start: 3, end: 4 }), {
    text: '参考 ',
    caret: 3,
  });
});
