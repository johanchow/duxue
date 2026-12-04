import assert from 'node:assert/strict';
import { test } from 'node:test';
import { resolveCatalogSource } from '../src/lib/catalog-source';

const active = {
  bundle: { files: { 'agents/old.json': { prompt: 'released' } } },
};
test('model-only pending edits do not masquerade as published configuration', async () => {
  const pending = {
    bundle: { files: { 'agents/old.json': { prompt: 'pending' } } },
  };
  const selected = await resolveCatalogSource(
    active,
    pending,
    async (bundle) => ({ bundle }),
  );
  assert.equal(selected.draftCatalog, false);
  assert.equal(selected.catalog.bundle, active.bundle);
});
test('new workflow inventory is explicitly shown as a draft', async () => {
  const pending = {
    bundle: {
      files: { ...active.bundle.files, 'workflows/observation.json': {} },
    },
  };
  const selected = await resolveCatalogSource(
    active,
    pending,
    async (bundle) => ({ bundle }),
  );
  assert.equal(selected.draftCatalog, true);
  assert.equal(selected.catalog.bundle, pending.bundle);
});
test('incompatible old release can be inspected through a valid upgrade draft', async () => {
  const pending = structuredClone(active);
  const selected = await resolveCatalogSource(
    active,
    pending,
    async (bundle) => {
      if (bundle === active.bundle) throw Error('obsolete contract');
      return { bundle };
    },
  );
  assert.equal(selected.draftCatalog, true);
  await assert.rejects(
    resolveCatalogSource(active, undefined, async () => {
      throw Error('invalid');
    }),
  );
});

test('a compatibility mismatch still exposes the published snapshot for read-only inspection', async () => {
  const reader = {
    id: 'edu.worksheet-page',
    kind: 'agent',
    implementation: 'llm',
  };
  const flow = {
    id: 'edu-worksheet-grading',
    kind: 'workflow',
    nodes: [{ id: 'read_pages', ref: reader.id }],
  };
  const release = {
    bundle: {
      format_version: 3,
      files: {
        'agents/edu.worksheet-page.json': reader,
        'workflows/edu-worksheet-grading.json': flow,
      },
    },
  };
  const selected = await resolveCatalogSource(
    release,
    undefined,
    async () => {
      throw Error(
        'code compatibility mismatch; validate the complete Admin snapshot',
      );
    },
    async () => ({
      [flow.id]: '逐页读卷，逐题核验',
      other: '另一个版本的流程',
    }),
  );
  assert.equal(selected.draftCatalog, false);
  assert.equal(selected.catalog.read_only, true);
  assert.equal(selected.catalog.workflows[flow.id], flow);
  assert.deepEqual(selected.catalog.workflow_descriptions, {
    [flow.id]: '逐页读卷，逐题核验',
  });
  assert.equal(selected.catalog.definitions[reader.id], reader);
  assert.deepEqual(selected.catalog.components[0].workflows, [flow.id]);
  assert.equal(selected.catalog.components[0].editable, false);
  assert.equal(selected.catalog.debug_capabilities, undefined);
});
