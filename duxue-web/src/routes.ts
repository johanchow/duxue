// Exact path shapes prevent using the Guardian session to reach unrelated APIs.
const id = '[0-9a-fA-F-]{36}';
const paths: Record<string, string[]> = {
  GET: [
    'v1/tasks',
    `v1/conversations/${id}/live-talk/reports`,
    `v1/conversations/${id}/live-talk/${id}`,
    'wards',
    'reports/daily',
    'evaluation/evening-reports',
    'guardian-members',
    `wards/${id}/devices`,
    'v1/conversations',
    `v1/conversations/${id}/messages`,
    `v1/conversations/${id}/ward-summary`,
    `v1/conversations/${id}/messages/${id}/images/[0-7]`,
    'v1/artifacts',
    `v1/agent/materials/${id}`,
    `v1/artifacts/${id}`,
    `v1/artifacts/${id}/export`,
    `v1/artifacts/${id}/versions/[1-9][0-9]*/delivery(/export)?`,
    `v1/artifacts/${id}/media-events`,
    `v1/artifacts/${id}/images/[0-7]`,
    `v1/artifacts/${id}/audio/${id}`,
    `guardian/courseware/${id}(/status|/photos)?`,
  ],
  POST: [
    `v1/conversations/${id}/messages/${id}/report-error`,
    'v1/tasks', 'v1/tasks/preview',
    `v1/tasks/${id}/run-now`, `v1/task-runs/${id}/(read|cancel)`,
    `v1/conversations/${id}/live-talk`,
    `v1/conversations/${id}/live-talk/${id}/(answers|join|messages|end|review/retry|report/save)`,
    'auth/contact/bind',
    'wards',
    `wards/${id}/(devices/invite|login-invite|guardian-invites)`,
    `guardian-invites/${id}/accept`,
    'v1/conversations',
    'v1/agent/turns',
    'v1/artifacts/delivery-order',
    'guardian/courseware',
    'guardian/experience/speech/speak',
    `guardian/courseware/${id}/(revisions|undo|redo|save|accept)`,
    `v1/artifacts/${id}/commands`,
  ],
  DELETE: [
    `v1/conversations/${id}`,
    `v1/artifacts/${id}`,
    `guardian/courseware/${id}`,
    `wards/${id}/guardian-members/(me|${id})`,
    `wards/${id}/guardian-invites/${id}`,
  ],
  PATCH: [
    `v1/tasks/${id}`,
    `v1/artifacts/${id}`,
    `guardian/courseware/${id}`,
    `v1/conversations/${id}`,
  ],
};
export function allowed(method: string, path: string) {
  return (paths[method] || []).some((pattern) =>
    new RegExp('^' + pattern + '$').test(path),
  );
}
