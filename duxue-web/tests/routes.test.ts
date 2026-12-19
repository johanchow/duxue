import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allowed } from '../src/routes.ts';
const id = '00000000-0000-0000-0000-000000000001';
test('only explicitly routed methods and resources receive a Guardian session', () => {
  for (const path of [
    'admin',
    'ward-auth/bind',
    'auth/refresh',
    'v1/agent/../admin',
    '//example.com',
    'v1/artifacts?other=1',
  ])
    assert.equal(allowed('POST', path), false);
  assert.equal(allowed('GET', 'v1/artifacts/' + id + '/images/0'), true);
  assert.equal(allowed('GET', 'v1/artifacts/' + id + '/images/7'), true);
  assert.equal(allowed('GET', 'v1/artifacts/' + id + '/images/8'), false);
  assert.equal(allowed('GET', 'v1/conversations/' + id + '/messages/' + id + '/images/7'), true);
  assert.equal(allowed('GET', 'v1/conversations/' + id + '/messages/' + id + '/images/8'), false);
  assert.equal(allowed('DELETE', 'v1/artifacts'), false);
  assert.equal(allowed('DELETE', 'v1/conversations/' + id), true);
  assert.equal(allowed('DELETE', 'v1/conversations'), false);
  assert.equal(allowed('PATCH', 'v1/conversations/' + id), true);
  assert.equal(allowed('POST', 'v1/agent/turns'), true);
  assert.equal(allowed('POST', 'v1/artifacts/delivery-order'), true);
  assert.equal(allowed('GET', 'v1/artifacts/delivery-order'), false);
  assert.equal(allowed('GET', 'v1/agent/turns'), false);
});

import { clientAddress } from '../src/client-address.ts';
test('auth rate limits follow the verified client address', () => {
  assert.equal(
    clientAddress('192.0.2.3', '192.0.2.55', '127.0.0.1'),
    '192.0.2.3',
  );
  assert.equal(
    clientAddress('127.0.0.1', '192.0.2.55', '127.0.0.1'),
    '192.0.2.55',
  );
  assert.equal(clientAddress('127.0.0.1', 'invalid', '127.0.0.1'), '127.0.0.1');
});
test('exports are downloadable only through the authenticated GET route', () => {
  const path = 'v1/artifacts/' + id + '/export';
  assert.equal(allowed('GET', path), true);
  assert.equal(allowed('POST', path), false);
});
test('media progress can be subscribed to with GET', () => {
  const path = 'v1/artifacts/' + id + '/media-events';
  assert.equal(allowed('GET', path), true);
  assert.equal(allowed('POST', path), false);
});
test('courseware revision accept is allowed only via POST', () => {
  const path = 'guardian/courseware/' + id + '/accept';
  assert.equal(allowed('POST', path), true);
  assert.equal(allowed('GET', path), false);
});

import { chatPathFor, parseChatThreadId } from '../src/chat-route.ts';
test('chat route helper builds and parses /chat/<threadId> paths cleanly', () => {
  assert.equal(chatPathFor(id), '/chat/' + id);
  assert.equal(chatPathFor(''), '/');
  assert.equal(chatPathFor('   '), '/');
  assert.equal(parseChatThreadId('/chat/' + id), id);
  assert.equal(parseChatThreadId('/chat/' + id + '/'), id);
  assert.equal(parseChatThreadId('/'), '');
  assert.equal(parseChatThreadId('/chat/'), '');
  assert.equal(parseChatThreadId('/chat/' + id + '/extra'), '');
});

test('material preview is a read-only resource', () => {
  assert.equal(allowed('GET', 'v1/agent/materials/' + id), true);
  assert.equal(allowed('POST', 'v1/agent/materials/' + id), false);
  assert.equal(allowed('GET', 'v1/agent/materials/other'), false);
});

test('delivery is versioned and read only', () => {
  for (const suffix of ['', '/export']) {
    const path = `v1/artifacts/${id}/versions/2/delivery${suffix}`;
    assert(allowed('GET',path));
    assert(!allowed('POST',path));
    assert(!allowed('GET',path.replace('/2/','/0/')));
  }
});

test('LiveTalk routes bind actions to one thread and never proxy provider callbacks', () => {
  const base = 'v1/conversations/' + id + '/live-talk';
  assert.equal(allowed('POST', base), true);
  assert.equal(allowed('GET', base + '/' + id), true);
  assert.equal(allowed('GET',base + '/reports'),true);
  for (const action of ['answers','join','messages','end','review/retry','report/save']) {
    const path = base + '/' + id + '/' + action;
    assert.equal(allowed('POST', path), true);
    assert.equal(allowed('GET', path), false);
  }
  assert.equal(allowed('POST','v1/live-talk/ims'),false);
  assert.equal(allowed('POST',base + '/join'),false);
});

test('inline speak TTS route is POST-only', () => {
  assert.equal(allowed('POST', 'guardian/experience/speech/speak'), true);
  assert.equal(allowed('GET', 'guardian/experience/speech/speak'), false);
});
