import type { Selection } from '../MaterialPicker';
import { useEffect, useRef } from 'react';
import { api, turn } from '../../../api';
import type { Data } from '../../../api/resources';

export function useChatTurn() {
  const attempts = useRef(
    new Map<string, { signature: string; command: string; keys: string[] }>(),
  );
  const drafts = useRef(new Map<string, { text: string; files: File[]; selections: Selection[] }>());
  const controllers = useRef(new Map<string, AbortController>());
  useEffect(() => {
    const active = controllers.current;
    return () => {
      for (const controller of active.values()) controller.abort();
      active.clear();
    };
  }, []);
  function abort(id: string) {
    const existing = controllers.current.get(id);
    if (existing) {
      existing.abort();
      controllers.current.delete(id);
    }
  }
  async function submit({
    id,
    signature,
    materials,
    content,
    revision,
    materialRefs,
    activeArtifact, stageObservation,
    kind,
    status,
    isAlive,
  }: {
    id: string;
    signature: string;
    materials: File[];
    content: string;
    revision?: Data;
    materialRefs?: Data[];
    activeArtifact?: Data;
    stageObservation?: Data;
    kind?: string;
    status: (value: string) => void;
    isAlive: () => boolean;
  }) {
    let pending = attempts.current.get(id);
    if (!pending || pending.signature !== signature) {
      pending = { signature, command: crypto.randomUUID(), keys: [] };
      attempts.current.set(id, pending);
    }
    for (const f of materials.slice(pending.keys.length)) {
      if (!isAlive()) return;
      pending.keys.push((await api('materials', 'POST', f)).key);
    }
    if (!isAlive()) return;
    const keys = pending.keys;
    status(revision ? '正在提交修订' : '已提交，正在处理');
    const answer = revision
      ? await api(
          revision.path + (revision.courseware ? '/revisions' : '/commands'),
          'POST',
          revision.courseware
            ? {
                command_id: pending.command,
                instruction: content,
                conversation_id: id,
                base_version_no: revision.number,
                expected_state_revision: revision.stateRevision,
                ...(revision.targetStepId
                  ? { target_step_id: revision.targetStepId }
                  : {}),
              }
            : {
                command_id: pending.command,
                action: 'revise',
                instruction: content,
                expected_revision: revision.stateRevision,
                ...(revision.blockTarget ? {target: revision.blockTarget, material_refs: materialRefs} : {}),
              },
          { 'X-Duxue-Thread-Id': id },
        )
      : await (async () => {
          abort(id);
          const controller = new AbortController();
          controllers.current.set(id, controller);
          try {
            return await turn(
              {
                thread_id: id,
                command_id: pending.command,
                mode: 'guardian_explain',
                content,
                attachment_keys: keys,
                ...(materialRefs?.length ? { material_refs: materialRefs } : {}),
                ...(stageObservation ? { stage_observation: stageObservation } : {}),
                ...(activeArtifact ? { active_artifact: activeArtifact } : {}),
                ...(kind ? { requested_artifacts: [kind] } : {}),
              },
              status,
              controller.signal,
            );
          } finally {
            if (controllers.current.get(id) === controller) {
              controllers.current.delete(id);
            }
          }
        })();
    return { keys, answer };
  }
  function complete(id: string, clearDraft: boolean) {
    abort(id);
    attempts.current.delete(id);
    if (clearDraft) drafts.current.delete(id);
  }
  return { drafts, submit, complete, abort };
}
