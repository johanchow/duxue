export type Data = Record<string, any>;
export type Resource = {
  artifact_id: string;
  artifact_type: string;
  title?: string;
  source?: string;
  version?: number;
  delivery_status?: string;
  verification_status?: string;
};
