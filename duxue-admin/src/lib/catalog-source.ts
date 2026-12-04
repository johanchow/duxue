function readPublishedCatalog(
  bundle: any,
  descriptions: Record<string, string>,
) {
  const workflows: Record<string, any> = {};
  const definitions: Record<string, any> = {};
  const files = Object.entries(bundle.files) as [string, any][];
  for (const [, doc] of files) {
    if (doc.kind === 'workflow') workflows[doc.id] = doc;
    if (['agent', 'gate', 'tool'].includes(doc.kind)) definitions[doc.id] = doc;
  }
  const components = files.flatMap(([file, doc]) => {
    if (!(doc.id in definitions)) return [];
    return [
      {
        id: doc.id,
        name: doc.display_name || doc.id,
        description: doc.description || '',
        kind: doc.kind,
        type:
          doc.kind === 'agent'
            ? doc.implementation === 'llm'
              ? 'model-agent'
              : 'code-agent'
            : doc.kind === 'gate'
              ? doc.implementation === 'judge'
                ? 'model-judge'
                : 'code-gate'
              : 'tool',
        implementation: doc.implementation,
        file,
        editable: false,
        workflows: Object.values(workflows).flatMap((flow) =>
          flow.invocation_agent === doc.id ||
          flow.nodes.some(
            (node: any) =>
              node.ref === doc.id ||
              definitions[node.ref]?.tools?.includes(doc.id),
          )
            ? [flow.id]
            : [],
        ),
      },
    ];
  });
  return {
    bundle,
    workflows,
    definitions,
    components,
    workflow_descriptions: Object.fromEntries(
      Object.entries(workflows).map(([id, flow]) => [
        id,
        descriptions[id] || flow.description || '尚未补充简介。',
      ]),
    ),
    read_only: true,
    counts: {
      workflows: Object.keys(workflows).length,
      components: components.length,
    },
  };
}

/** Keep the displayed inventory tied to one explicit release or draft snapshot. */
export async function resolveCatalogSource(
  active: any,
  pending: any,
  load: (bundle: any) => Promise<any>,
  loadDescriptions: () => Promise<Record<string, string>> = async () => ({}),
) {
  const addedUnits =
    pending &&
    Object.keys(pending.bundle.files).some(
      (name) => !active?.bundle?.files?.[name],
    );
  const draftCatalog = !!addedUnits || !active;
  const sourceBundle = draftCatalog ? pending?.bundle : active.bundle;
  if (!sourceBundle) throw new Error('管理库尚无配置，请先导入完整配置快照');
  try {
    try {
      return { catalog: await load(sourceBundle), draftCatalog };
    } catch (error) {
      if (!pending || draftCatalog) throw error;
      return { catalog: await load(pending.bundle), draftCatalog: true };
    }
  } catch (error) {
    if (
      active?.bundle?.format_version !== 3 ||
      !(error instanceof Error) ||
      error.message !==
        'code compatibility mismatch; validate the complete Admin snapshot'
    )
      throw error;
    // This branch provides saved documents for viewing only. Executable
    // configurations still come exclusively from the validated catalog.
    const descriptions = await loadDescriptions().catch(() => ({}));
    return {
      catalog: readPublishedCatalog(active.bundle, descriptions),
      draftCatalog: false,
    };
  }
}
