import type { Data } from '../../api/resources';

export interface ProblemSubquestion {
  id: string;
  label: string;
  goal?: string;
}

export interface ProblemCardModel {
  teachingMode: 'problem_walkthrough' | 'concept_exploration';
  stemText: string;
  photoCount: number;
  subquestions: ProblemSubquestion[];
  hasVerifiedSolution: boolean;
  summaryAnswer: string;
  finalAnswers: string[];
  approaches: Data[];
}

/**
 * Derive clean host Problem Card data for interactive courseware.
 * Never falls back to raw `prompt_text` (which contains creation instructions).
 */
export function buildProblemCardModel(data?: Data): ProblemCardModel | null {
  if (!data) return null;
  const teachingMode: 'problem_walkthrough' | 'concept_exploration' =
    data.teaching_mode === 'concept_exploration'
      ? 'concept_exploration'
      : 'problem_walkthrough';
  const source = data.problem_source;
  const vs = data.verification_summary;
  const isSolvedSubject = Boolean(vs && vs.subject && vs.subject !== 'principle_demo');
  const photoCount = Number(source?.photo_count ?? data.photo_count ?? 0) || 0;
  const stemText = String(
    (source && typeof source.stem_text === 'string' ? source.stem_text : '') ||
      (isSolvedSubject && typeof vs?.stem_text === 'string' ? vs.stem_text : ''),
  ).trim();
  const subquestions: ProblemSubquestion[] = Array.isArray(source?.subquestions)
    ? source.subquestions
        .filter((item: Data) => item && typeof item.label === 'string')
        .map((item: Data, i: number) => ({
          id: String(item.id || `q${i + 1}`),
          label: String(item.label),
          ...(item.goal ? { goal: String(item.goal) } : {}),
        }))
    : [];

  if (teachingMode === 'concept_exploration' && photoCount === 0 && !stemText) {
    return null;
  }
  if (!stemText && photoCount === 0 && subquestions.length === 0) {
    return null;
  }

  const summaryAnswer = isSolvedSubject ? String(vs?.summary_answer || '').trim() : '';
  const finalAnswers =
    isSolvedSubject && Array.isArray(vs?.final_answers)
      ? vs.final_answers.map((x: unknown) => String(x || '').trim()).filter(Boolean)
      : [];
  const approaches = isSolvedSubject && Array.isArray(vs?.approaches) ? vs.approaches : [];
  const hasVerifiedSolution = Boolean(
    source?.has_verified_solution ??
      (isSolvedSubject &&
        ['high', 'medium'].includes(String(vs?.confidence || '')) &&
        Boolean(summaryAnswer || finalAnswers.length || approaches.length)),
  );

  return {
    teachingMode,
    stemText,
    photoCount,
    subquestions,
    hasVerifiedSolution,
    summaryAnswer,
    finalAnswers,
    approaches,
  };
}

export function teachingModeLabel(
  teachingMode: unknown,
  locale: 'zh-CN' | 'en-US',
): string | null {
  if (teachingMode === 'problem_walkthrough') {
    return locale === 'en-US' ? 'Interactive Walkthrough' : '动态讲题';
  }
  if (teachingMode === 'concept_exploration') {
    return locale === 'en-US' ? 'Interactive Exploration' : '互动探索';
  }
  return null;
}
