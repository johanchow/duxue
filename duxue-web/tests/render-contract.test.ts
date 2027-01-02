import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { stageLabels } from '../src/api.ts';
import {
  COURSEWARE_FAILURE_MESSAGES,
  artifactLabels,
  verificationLabels,
} from '../src/workbench.ts';

import {
  blockKinds,
  containerKinds,
  docLayoutModes,
  parseBlock,
} from '../src/api/artifact-block.ts';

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
    [...contract.artifact_blocks, ...contract.reference_blocks].sort(),
  );
  assert.deepEqual([...containerKinds], [...contract.container_kinds]);
  assert.deepEqual([...docLayoutModes], [...contract.doc_layout_modes]);
  for (const kind of blockKinds) assert.equal(parseBlock({ kind }).kind, kind);
  const samples = contract.block_samples;
  const audio = parseBlock(samples.audio);
  assert.ok(audio.kind === 'audio_asset');
  assert.equal(audio.data_url, samples.audio.data_url);
  const stage = parseBlock(samples.stage);
  assert.equal(stage.kind, 'stage_ref');
  if (stage.kind === 'stage_ref') {
    assert.equal(stage.artifact_id, samples.stage.artifact_id);
    assert.equal(stage.version, 2);
    assert.equal(stage.available, true);
  }
  for (const raw of [samples.missing_stage, {...samples.stage, stage_summary: {}},
    ...[0, -1, 2.5, '2'].map(version => ({ ...samples.stage,
      stage_summary: {...samples.stage.stage_summary, version} }))]) {
    const invalid = parseBlock(raw);
    assert.ok(invalid.kind === 'stage_ref');
    assert.equal(invalid.available, false);
  }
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

test('audio blocks accept MP3 and reject unsafe addresses', () => {
  for (const data_url of [
    'data:audio/mpeg;base64,YWJj',
    'https://cdn.example.org/read.mp3',
    '/api/v1/artifacts/sample/audio/reading?version=1',
  ]) {
    assert.deepEqual(parseBlock({ kind: 'audio_asset', data_url, mime_type: 'audio/mpeg', title: '朗读' }), {
      kind: 'audio_asset', block_id: undefined, heading: undefined, data_url,
      mime_type: 'audio/mpeg', title: '朗读', caption: undefined,
    });
  }
  for (const data_url of [
    'javascript:alert(1)', 'data:text/html;base64,YWJj', 'data:audio/mpeg;base64,<html>',
    'http://example.org/a.mp3', '//example.org/a.mp3', '/api/../outside', '/api/\\example.org',
    '/api/v1/private', '/api/v1/artifacts/sample/audio/reading?version=0',
  ]) {
    const block = parseBlock({ kind: 'audio_asset', data_url });
    assert.ok(block.kind === 'audio_asset');
    assert.equal(block.data_url, undefined);
  }
});

test('one private stage read returns only registered numeric values and times out safely', async () => {
  const { readStageParameters, stageParameters } = await import('../src/api/mathstage.ts');
  const spec = contract.mathstage_state;
  let reads = 0;
  const frame = {
    postMessage(message: unknown, target: string, [port]: MessagePort[]) {
      reads++;
      assert.deepEqual(message, { type: spec.request });
      assert.equal(target, '*');
      port.postMessage({ version: spec.version, parameters: { tilt: 0 }, observations: { count: 362, slope: null }, scene: 'private' });
      port.close();
    },
  } as unknown as Window;
  assert.deepEqual(await readStageParameters(frame), { parameters: { tilt: 0 }, observations: { count: 362, slope: null } });
  assert.deepEqual(stageParameters({version: 1, parameters:{x:0}}), {parameters:{x:0}});
  assert.equal(stageParameters({version: 2, parameters:{}, observations:{x:'9'}}), undefined);
  assert.equal(reads, 1);
  const silent = { postMessage(_: unknown, _target: string, [port]: MessagePort[]) { port.close(); } };
  assert.equal(await readStageParameters(silent as unknown as Window, 5), undefined);
  for (const parameters of [{ bad: NaN }, { bad: '1' }, { 'bad-name': 0 }, {},
    Object.fromEntries(Array.from({length: spec.max_parameters + 1}, (_,i) => ['x'+i, i]))]) {
    assert.equal(stageParameters({version: 1, parameters}), undefined);
  }
});

test('walkthrough snapshots and commands bind the exact question and step', async () => {
  const { stageParameters, controlStage } = await import('../src/api/mathstage.ts');
  const pos = {view:'walkthrough', subquestionId:'q1', currentStep:0};
  const snapshot = {...pos, version:1, parameters:{}, text:'untrusted'};
  assert.deepEqual(stageParameters(snapshot), {view:'walkthrough', subquestion_id:'q1', current_step:0, parameters:{}});
  for (const bad of [{currentStep:true}, {progress:1.1}, {subquestionId:''}, {view:'problem'}])
    assert.equal(stageParameters({...snapshot, ...bad}), undefined);
  const frame = {postMessage(_: unknown, __: string, [port]: MessagePort[]) {
    port.postMessage({...pos, status:'applied', text:'untrusted'});
    port.close();
  }} as unknown as Window;
  assert.equal(await controlStage(frame, {op:'gotoStep', subquestionId:'q2', currentStep:0}), undefined);
  assert.deepEqual(await controlStage(frame, {op:'pause'}), {subquestionId:'q1', currentStep:0});
});
