export type SupportedLocale = 'zh-CN' | 'en-US';

export const LOCALE_STORAGE_KEY = 'duxue_ui_locale';

export function normalizeLocale(raw?: string | null): SupportedLocale {
  if (!raw) return 'zh-CN';
  const lowered = raw.trim().toLowerCase();
  if (lowered.startsWith('en')) return 'en-US';
  return 'zh-CN';
}

export function getActiveLocale(): SupportedLocale {
  if (typeof window === 'undefined') return 'zh-CN';
  try {
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (saved) return normalizeLocale(saved);
  } catch {
    /* ignore storage errors */
  }
  return normalizeLocale(window.navigator?.language);
}

export function getBrowserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    return '';
  }
}

export const STAGE_LABELS: Record<SupportedLocale, Record<string, string>> = {
  'zh-CN': {
    read: '读取材料',
    solve: '核验解题过程',
    explain: '组织讲解',
    route: '理解任务',
    draft: '拟定教学内容',
    check: '检查教学内容',
    revise: '修订草稿',
    recheck: '复核修订结果',
    verify_grading: '逐题核验作答',
    inspect_regions: '放大查看图片细节',
    compute_batch: '复算中',
    search_sources: '查找参考资料',
    author_lesson: '编排讲义与练习',
    verify_variants: '独立自验变式题',
    author_creative: '制作教学素材',
    plan_stage: '设计互动', author_stage: '制作互动演示', test_stage: '测试操作', fix_stage: '调整演示', review_stage: '核对演示内容',
  },
  'en-US': {
    read: 'Reading material',
    solve: 'Verifying solution',
    explain: 'Structuring explanation',
    route: 'Understanding request',
    draft: 'Drafting content',
    check: 'Reviewing content',
    revise: 'Revising draft',
    recheck: 'Rechecking revision',
    verify_grading: 'Grading responses',
    inspect_regions: 'Inspecting image details',
    compute_batch: 'Checking calculations',
    search_sources: 'Looking up sources',
    author_lesson: 'Authoring lesson & exercises',
    verify_variants: 'Verifying variant problems',
    author_creative: 'Creating teaching materials',
    plan_stage: 'Planning interaction', author_stage: 'Building demonstration', test_stage: 'Testing controls', fix_stage: 'Adjusting demonstration', review_stage: 'Reviewing demonstration',
  },
};

export const MESSAGES = {
  'zh-CN': {
    brandName: '知芽',
    appTitle: '知芽工作台 · 教师与家长的 AI 教育工作台',
    toggleLanguageAria: '切换界面语言',
    captchaLoading: '加载安全验证…',
    captchaRetry: '重试人机验证',
    sectionWorkbench: '工作台',
    sectionLibrary: '资源库',
    navSignIn: '登录 / 开启',
    navSignOut: '退出登录',
    errorAccountNotFound: '该联系方式尚未注册，可使用当前验证码注册。',
    errorAccountExists: '该联系方式已有账号，请登录。',
    errorRateLimited: '操作频繁，请稍后重试',
    errorConflict: '内容版本已更新，请重新打开',
    errorUnavailable: '服务暂不可用，请稍后重试',
    errorGeneric: '操作失败，请重试',
  },
  'en-US': {
    brandName: 'Zhiya',
    appTitle: 'Zhiya Studio · AI Teaching Workspace for Teachers & Parents',
    toggleLanguageAria: 'Switch interface language',
    captchaLoading: 'Loading verification…',
    captchaRetry: 'Retry verification',
    sectionWorkbench: 'Workspace',
    sectionLibrary: 'Library',
    navSignIn: 'Sign In',
    navSignOut: 'Sign Out',
    errorAccountNotFound: 'Account not found. You can register with this verification code.',
    errorAccountExists: 'An account already exists for this contact. Please sign in.',
    errorRateLimited: 'Too many requests. Please try again later.',
    errorConflict: 'Content version changed. Please reopen.',
    errorUnavailable: 'Service temporarily unavailable. Please try again.',
    errorGeneric: 'Request failed. Please try again.',
  },
} as const;

export type MessageKey = keyof (typeof MESSAGES)['zh-CN'];

export function translate(locale: SupportedLocale, key: MessageKey): string {
  return MESSAGES[locale][key] ?? MESSAGES['zh-CN'][key];
}

export function getStageLabel(stage: string, locale: SupportedLocale = getActiveLocale()): string {
  return STAGE_LABELS[locale][stage] || STAGE_LABELS['zh-CN'][stage] || stage;
}
