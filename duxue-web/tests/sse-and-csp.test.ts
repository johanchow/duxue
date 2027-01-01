import test from 'node:test';
import assert from 'node:assert/strict';
import { createSseParser } from '../src/api/sse.ts';
import { injectMathStageCsp, MATHSTAGE_CSP_META } from '../src/api/mathstage.ts';

test('SSE parser handles chunked delivery, CRLF, comments, and multi-line data', () => {
  const frames: Array<{ event?: string; data: string }> = [];
  const parser = createSseParser(frame => frames.push(frame));

  parser.feed(': keep-alive\r\n\r\n');
  parser.feed('event: update\r\nda');
  parser.feed('ta: {"a":1}\r\ndata: {"b":2}\r\n\r\n');
  parser.feed('data: {"type":"result","value":{"ok":true}}\n\n');
  parser.end();

  assert.deepEqual(frames, [
    { event: 'update', data: '{"a":1}\n{"b":2}' },
    { data: '{"type":"result","value":{"ok":true}}' },
  ]);
});

test('injectMathStageCsp prepends strict CSP with connect-src none', () => {
  const withHead = injectMathStageCsp('<!doctype html><html><head><title>x</title></head><body></body></html>');
  assert.ok(withHead.includes("connect-src 'none'"));
  assert.ok(withHead.indexOf(MATHSTAGE_CSP_META) < withHead.indexOf('<title>x</title>'));

  const bare = injectMathStageCsp('<div>hello</div>');
  assert.ok(bare.startsWith(MATHSTAGE_CSP_META));
});
