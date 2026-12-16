import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { useI18n } from '../../i18n';
import type { Resource } from '../../api/resources';
import type { Target } from '../../api/delivery';
import {
  buildDeliveryQueueUrl,
  MAX_DELIVERY_QUEUE_ITEMS,
  parseDeliveryQueue,
  type DeliveryQueueState,
  validTarget,
} from '../../api/delivery-queue';

function target(item: Resource): Target {
  return { id: item.artifact_id, version: item.version ?? 0 };
}

export function useDeliveryQueue(report: (error: string) => void) {
  const { pick } = useI18n();
  const [deliveryQueue, setQueue] = useState<DeliveryQueueState>();
  const [queueDraft, setQueueDraft] = useState<Resource[]>([]);
  const [ordering, setOrdering] = useState(false);
  const [instruction, setInstruction] = useState('');
  const [restored, setRestored] = useState(false);
  const revision = useRef(0);

  useEffect(() => {
    function restore() {
      setQueue(parseDeliveryQueue(window.location.search));
      setRestored(true);
    }
    restore();
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);

  function sync(next?: DeliveryQueueState, push = false) {
    const url = buildDeliveryQueueUrl(location.pathname, location.search, next);
    if (push) history.pushState(null, '', url);
    else history.replaceState(history.state, '', url);
    setQueue(next);
  }

  function openDeliveryQueue(items: Target[]) {
    if (!items.length || !items.every(validTarget)) {
      report(
        pick(
          '资源版本不可用，请刷新资源库后重选。',
          'Refresh the library and select available versions.',
        ),
      );
      return;
    }
    setRestored(false);
    sync({ items, index: 0 }, true);
  }

  function navigateDeliveryQueue(index: number) {
    if (deliveryQueue?.items[index]) sync({ ...deliveryQueue, index });
  }

  function edit(items: Resource[]) {
    revision.current++;
    setQueueDraft(items);
  }

  function toggleQueueDraft(item: Resource) {
    if (queueDraft.some((x) => x.artifact_id === item.artifact_id)) {
      edit(queueDraft.filter((x) => x.artifact_id !== item.artifact_id));
    } else if (!validTarget(target(item))) {
      report(
        pick('该资源没有可用版本。', 'This resource has no available version.'),
      );
    } else if (queueDraft.length >= MAX_DELIVERY_QUEUE_ITEMS) {
      report(
        pick(
          `最多选择 ${MAX_DELIVERY_QUEUE_ITEMS} 份资源。`,
          `Select up to ${MAX_DELIVERY_QUEUE_ITEMS} resources.`,
        ),
      );
    } else {
      edit([...queueDraft, item]);
    }
  }

  async function suggestOrder() {
    const stamp = ++revision.current;
    setOrdering(true);
    report('');
    try {
      const result = await api('v1/artifacts/delivery-order', 'POST', {
        items: queueDraft.map(target),
        instruction:
          instruction.trim() ||
          pick(
            '由浅入深，先讲前置知识',
            'Prerequisites first, then increasing difficulty',
          ),
      });
      if (stamp !== revision.current) return;
      const ordered = (result.items as Target[]).map((t) =>
        queueDraft.find(
          (r) => r.artifact_id === t.id && r.version === t.version,
        ),
      );
      if (
        ordered.length !== queueDraft.length ||
        ordered.includes(undefined) ||
        new Set(ordered).size !== ordered.length
      )
        throw new Error();
      edit(ordered as Resource[]);
    } catch {
      if (stamp === revision.current)
        report(
          pick(
            'AI 排序暂不可用，已保留原顺序。',
            'Ordering unavailable. Original order kept.',
          ),
        );
    } finally {
      setOrdering(false);
    }
  }

  return {
    deliveryQueue,
    queueDraft,
    restored,
    ordering,
    instruction,
    suggestOrder,
    toggleQueueDraft,
    setInstruction: (value: string) => {
      revision.current++;
      setInstruction(value);
    },
    moveEarlier: (i: number) => {
      const copy = [...queueDraft];
      [copy[i - 1], copy[i]] = [copy[i], copy[i - 1]];
      edit(copy);
    },
    clearQueue: () => {
      edit([]);
      setInstruction('');
    },
    openDelivery: (item: Target) => openDeliveryQueue([item]),
    startQueue: () => openDeliveryQueue(queueDraft.map(target)),
    closeDelivery: () => sync(),
    navigateDeliveryQueue,
  };
}
