import assert from 'node:assert/strict';
import { test } from 'node:test';
import { solveSlots } from '../src/lib/solve-policy';

test('solve policy uses the validated graph and its own model bindings', () => {
  const id = 'tutoring-blueprint';
  const nodes = ['ordinary', 'primary', 'alternative', 'finish'].map((key) => ({
    id: id + '.' + key,
    ref: key === 'alternative' ? 'other' : 'main',
  }));
  const catalog = {
    workflows: { [id]: { nodes } },
    definitions: { main: { models: [{ name: 'snapshot' }] } },
  };
  assert.deepEqual(solveSlots(catalog), []);
  const slots = solveSlots({ ...catalog, code_workflows: [id] });
  assert.equal(slots.length, 3);
  assert.equal(slots[1].models[0].name, 'snapshot');
  assert.deepEqual(slots[2].models, []);
});

import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { SolveTiers } from '../src/components/solve-tiers';

test('tier matrix edits only the allowed knobs in a writable draft', () => {
  const policy = {
    T0: { foreground: 'off', foreground_seconds: 17 },
    T1: {
      foreground: 'low',
      foreground_seconds: 22,
      reasoning: 'model',
      route_seconds: 38,
      allow_backup: false,
    },
    T2: {
      foreground: 'medium',
      foreground_seconds: 31,
      reasoning: 'high',
      route_seconds: 70,
    },
  };
  const frozen = renderToStaticMarkup(createElement(SolveTiers, { policy }));
  const draft = renderToStaticMarkup(
    createElement(SolveTiers, { policy, change: () => {} }),
  );
  assert.equal((frozen.match(/disabled=""/g) || []).length, 11);
  assert.doesNotMatch(draft, /disabled=|T0 reasoning|T0 route_seconds/);
  assert.match(draft, /value="38"/);
  assert.match(draft, /T1 允许备用模型/);
  assert.doesNotMatch(draft, /T2 允许备用模型|checked=/);
  assert.match(draft, /双路并行核验/);
});
