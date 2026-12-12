import type { Data, Resource } from './api/resources';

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
  human_confirmed: '人工已确认',
  correct: '正确',
  partial: '部分正确',
  not_applicable: '开放题免自验',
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

export const COURSEWARE_FAILURE_MESSAGES: Record<string, string> = {
  problem_context_missing:
    '缺少具体题目内容或题图，请补充完整题目或上传题图后重试。',
  output_length_truncated:
    '本次要求的互动功能较多，单次生成的课件代码超出长度上限，未能完整输出。',
  model_timeout: '生成服务响应超时，可能是当前任务耗时过长或服务短暂繁忙。',
  model_output_invalid: '模型未返回符合格式的课件结构，未能完成生成。',
  html_sandbox_failed:
    '互动演示在离线沙箱自检中出现异常，自动修复后仍未稳定。',
  pedagogical_review_failed:
    '独立教学审核发现演示步骤或数值与核验结论存在偏差，已拦截发布。',
  mathstage_budget_exhausted:
    '生成与自动修复已达到次数上限，未能产出稳定版本。',
  output_safety_blocked: '内容未通过安全审核，请调整描述后重试。',
  production_failed: '互动课件未能完成生成，请调整要求或重试。',
};

export const artifactLabels: Record<string, string> = {
  lesson_pack: '教案与练习',
  grading_report: '批改诊断',
  interactive_courseware: '互动课件',
  creative_work: '图解与创作',
};
