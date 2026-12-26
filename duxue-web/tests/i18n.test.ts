import test from 'node:test';
import assert from 'node:assert/strict';
import {
  getStageLabel,
  MESSAGES,
  normalizeLocale,
  STAGE_LABELS,
  translate,
} from '../src/i18n/messages.ts';

test('normalizeLocale maps English tags to en-US and defaults others to zh-CN', () => {
  assert.equal(normalizeLocale('en'), 'en-US');
  assert.equal(normalizeLocale('en-GB'), 'en-US');
  assert.equal(normalizeLocale('zh-CN'), 'zh-CN');
  assert.equal(normalizeLocale(undefined), 'zh-CN');
});

test('zh-CN and en-US message catalogs and stage labels share identical keys', () => {
  assert.deepEqual(
    Object.keys(MESSAGES['zh-CN']).sort(),
    Object.keys(MESSAGES['en-US']).sort(),
  );
  assert.deepEqual(
    Object.keys(STAGE_LABELS['zh-CN']).sort(),
    Object.keys(STAGE_LABELS['en-US']).sort(),
  );
  assert.equal(translate('en-US', 'sectionWorkbench'), 'Workspace');
  assert.equal(translate('zh-CN', 'sectionWorkbench'), '工作台');
  assert.equal(getStageLabel('solve', 'en-US'), 'Verifying solution');
  assert.equal(getStageLabel('solve', 'zh-CN'), '核验解题过程');
});

test('live tool stages have labels in both client languages', () => {
  for (const stage of ['inspect_regions', 'compute_batch', 'search_sources']) {
    assert.notEqual(getStageLabel(stage, 'zh-CN'), stage);
    assert.notEqual(getStageLabel(stage, 'en-US'), stage);
  }
});
