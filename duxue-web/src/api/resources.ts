export type ContainerKind = 'block_doc' | 'interactive_stage';
export type DocLayoutMode = 'scroll' | 'paged' | 'print';
export type Data = Record<string, any>;
export type Resource = {
  artifact_id: string;
  artifact_type: string;
  container_kind?: ContainerKind;
  title?: string;
  source?: string;
  version?: number;
  delivery_status?: string;
  verification_status?: string;
};
