import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { defaultEditingOnArtifactOpen } from '../src/workbench.ts';

test('opening any artifact defaults the main composer to normal chat instead of locking into revision mode', () => {
  for (const type of ['lesson_pack', 'grading_report', 'interactive_courseware', 'creative_work', undefined]) {
    assert.equal(
      defaultEditingOnArtifactOpen(type),
      false,
      `artifact_type=${String(type)} must default to normal chat so users can switch skills (e.g. lesson_pack -> interactive_courseware)`,
    );
  }
});

test('Workspace initializes editing=false and delegates showResource to defaultEditingOnArtifactOpen', () => {
  const src = readFileSync(new URL('../src/Workspace.tsx', import.meta.url), 'utf8');
  assert.match(src, /\[editing,\s*setEditing\]\s*=\s*useState\(false\)/);
  assert.match(src, /setEditing\(defaultEditingOnArtifactOpen\(next\?\.artifact_type\)\)/);
  assert.doesNotMatch(src, /setEditing\(next\?\.artifact_type !== 'creative_work'\)/);
});
