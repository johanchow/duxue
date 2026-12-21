import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildProblemCardModel, teachingModeLabel } from '../src/features/artifact/problemCardModel.ts';

test('problem_walkthrough builds clean problem card without leaking prompt_text creation instructions', () => {
  const model = buildProblemCardModel({
    teaching_mode: 'problem_walkthrough',
    prompt_text: '根据上传图片制作1个可交互讲解的动态课件，支持调节质量比',
    photo_count: 1,
    problem_source: {
      stem_text: '光滑水平面上左右两列相同小钢球，每列 n 个。',
      photo_count: 1,
      subquestions: [
        { id: 'q1', label: '第 (1) 问', goal: '等质量弹性正碰速度交换' },
        { id: 'q2', label: '第 (2) 问', goal: '3m 碰撞后玻璃球速度大小' },
      ],
      has_verified_solution: true,
    },
    verification_summary: {
      subject: '物理',
      confidence: 'high',
      summary_answer: '(1) v0; (2) v0/2',
    },
  });
  assert(model !== null);
  assert.equal(model.stemText, '光滑水平面上左右两列相同小钢球，每列 n 个。');
  assert.doesNotMatch(model.stemText, /制作1个可交互讲解/);
  assert.equal(model.photoCount, 1);
  assert.equal(model.subquestions.length, 2);
  assert.equal(model.hasVerifiedSolution, true);
  assert.equal(model.summaryAnswer, '(1) v0; (2) v0/2');
});

test('concept_exploration without photos or stem omits host problem card', () => {
  const model = buildProblemCardModel({
    teaching_mode: 'concept_exploration',
    prompt_text: '帮我做一个曹冲称象互动实验',
    photo_count: 0,
    problem_source: null,
    verification_summary: { subject: 'principle_demo', confidence: 'low', stem_text: '帮我做一个曹冲称象互动实验' },
  });
  assert.equal(model, null);
});

test('teachingModeLabel maps dual modes for zh-CN and en-US', () => {
  assert.equal(teachingModeLabel('problem_walkthrough', 'zh-CN'), '动态讲题');
  assert.equal(teachingModeLabel('concept_exploration', 'zh-CN'), '互动探索');
  assert.equal(teachingModeLabel('problem_walkthrough', 'en-US'), 'Interactive Walkthrough');
  assert.equal(teachingModeLabel(undefined, 'zh-CN'), null);
});

test('fullscreen DeliveryView renders floating original-problem toggle and popover overlay', () => {
  const src = readFileSync(new URL('../src/features/artifact/DeliveryView.tsx', import.meta.url), 'utf8');
  assert.match(src, /CoursewareProblemCard/);
  assert.match(src, /查看原题/);
  assert.match(src, /delivery-problem-popover/);
});
