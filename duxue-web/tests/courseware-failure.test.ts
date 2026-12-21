import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getCoursewareFailureMessages } from '../src/workbench.ts';

test('sandbox failures without a repair receipt do not claim retries', () => {
  for (const locale of ['zh-CN', 'en-US'] as const) {
    assert.doesNotMatch(getCoursewareFailureMessages(locale).html_sandbox_failed, /自动修复后|after auto-repair/);
  }
});
