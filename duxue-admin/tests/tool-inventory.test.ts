import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { ToolInventory } from '../src/components/tool-inventory';

test('tool detail shows only model slots referenced by the related graph', () => {
  const tool = {
    id: 'problem.solve_and_verify',
    workflow: 'tutoring-blueprint',
    allowed_roles: ['teacher'],
    skills: ['edu.worksheet_review'],
    timeout_ms: 60000,
    handler: 'app.application.tools.workflows.problem_solving.handler',
  };
  const catalog = {
    runtime_tools: [tool, { ...tool, id: 'math.compute', workflow: null }],
    workflows: {
      'tutoring-blueprint': { nodes: [{ ref: 'solver' }, { ref: 'solver' }] },
    },
    definitions: {
      solver: { id: 'solver', models: [{ name: 'model-a' }] },
      other: { id: 'other', models: [{ name: 'model-b' }] },
    },
  };
  function render(id?: string) {
    return renderToStaticMarkup(
      createElement(ToolInventory, { catalog, id, navigate: () => {} }),
    );
  }
  assert.match(render(), /math.compute/);
  const html = render(tool.id);
  assert.equal(html.split('model-a').length, 2);
  assert.doesNotMatch(html, /model-b/);
  assert.match(html, /查看流程与策略/);
  assert.match(html, /edu.worksheet_review/);
  assert.match(html, /运行记录/);
  assert.doesNotMatch(render('math.compute'), /查看流程与策略/);
  assert.match(render('missing'), /未注册/);
});
