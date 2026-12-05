import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { stageLabels } from '../src/api.ts';
import {
  COURSEWARE_FAILURE_MESSAGES,
  artifactLabels,
  verificationLabels,
} from '../src/workbench.ts';

import { blockKinds, parseBlock } from '../src/api/artifact-block.ts';

import { unsupportedAllowlist, chatVisualCaption } from '../src/api/visual.ts';
import { bridgeEvents, stageEvent } from '../src/api/mathstage.ts';

const contract = JSON.parse(
  readFileSync(
    new URL('../../contracts/render/contract.json', import.meta.url),
    'utf8',
  ),
);

test('published SSE stages and grading statuses have user-facing labels', () => {
  assert.deepEqual(
    Object.keys(stageLabels).sort(),
    [...contract.sse_stages].sort(),
  );
  assert.deepEqual(
    Object.keys(artifactLabels).sort(),
    [...contract.artifact_types].sort(),
  );
  assert.deepEqual(
    Object.keys(COURSEWARE_FAILURE_MESSAGES).sort(),
    [...contract.courseware_failure_reasons, ...contract.legacy_courseware_failure_reasons].sort(),
  );
  for (const status of contract.grading_statuses)
    assert.ok(verificationLabels[status]);
});

test('all contract block kinds parse, with forward-compatible fallback', () => {
  assert.deepEqual(
    [...blockKinds].sort(),
    [...contract.artifact_blocks].sort(),
  );
  for (const kind of blockKinds) assert.equal(parseBlock({ kind }).kind, kind);
  assert.equal(parseBlock({ kind: 'future' }).kind, 'unknown');
});

test('bridge and chat visual fallback cover the complete vocabulary', () => {
  assert.deepEqual(
    [...bridgeEvents].sort(),
    [...contract.mathstage_bridge_events].sort(),
  );
  for (const type of bridgeEvents)
    assert.equal(stageEvent({ type })?.type, type);
  assert.equal(stageEvent({ type: 'unknown' }), undefined);
  assert.deepEqual(
    [...unsupportedAllowlist.chatVisual].sort(),
    [...contract.visual_kinds].sort(),
  );
  for (const kind of contract.visual_kinds)
    assert.equal(chatVisualCaption({ kind, alt: '等腰三角形' }), '等腰三角形');
  assert.equal(chatVisualCaption({ kind: 'unknown', alt: '图' }), undefined);
});


import { parseChatMediaList } from '../src/api/chat-media.ts';

test('chat media contract parses image/audio/video and degrades unknown kinds safely', () => {
  const items = parseChatMediaList([
    {
      kind: 'image',
      url: 'data:image/jpeg;base64,abc',
      title: '荔林小学',
      source_title: '官网',
      source_url: 'https://example.org/school',
    },
    {
      kind: 'audio',
      url: 'https://cdn.example.org/read.mp3',
      title: '朗读',
      duration_ms: 8500,
    },
    {
      kind: 'video',
      url: 'https://cdn.example.org/exp.mp4',
      poster_url: 'https://cdn.example.org/p.jpg',
    },
    {
      kind: '3d_model',
      source_url: 'https://example.org/model',
      title: '未来扩展类型',
    },
    {
      kind: 'image',
      url: 'javascript:alert(1)',
    },
  ]);
  assert.deepEqual(
    items.map((x) => x.kind),
    ['image', 'audio', 'video', 'unknown'],
  );
  assert.equal(items[3].rawKind, '3d_model');
});
