import type { Data, Resource } from './Artifact';

export function artifactReferences(message: Data): Resource[] {
  const refs: Resource[] = message.artifacts?.length ? [...message.artifacts] :
    message.artifact_id ? [message as Resource] : [];
  if (message.courseware_id)
    refs.push({ artifact_id: message.courseware_id, artifact_type: 'interactive_courseware' });
  const seen = new Set<string>();
  return refs.filter(({ artifact_id }) => {
    if (seen.has(artifact_id)) return false;
    seen.add(artifact_id);
    return true;
  });
}

export const verificationLabels: Record<string, string> = {
  verified: '已核验',
  correct: '正确',
  incorrect: '需订正',
  low_confidence: '待人工复核',
  needs_manual_review: '待人工复核',
  partial_needs_review: '待人工复核',
  unverified_custom: '未核验',
};

export const deliveryLabels: Record<string, string> = {
  ready: '已就绪',
  drafting: '制作中',
  revising: '修订中',
  failed: '未完成',
  unavailable: '资源不可用',
};
