import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react';
import { api } from '../../api';
import type { Data } from '../../api/resources';
import { useI18n } from '../../i18n';

export type Selection = { label: string; ref: Data };

export type MentionMenuHandle = {
  onKeyDown: (key: string) => boolean;
};

type MentionOption = {
  key: string;
  id: string;
  title: string;
  badge?: string;
};

export function MaterialPicker({
  close,
  source,
}: {
  close: () => void;
  source: Data;
}) {
  const { pick } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const [detail, setDetail] = useState<Data>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    dialog.current?.showModal();
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError('');
      try {
        const version = source.ref_type === 'artifact' ? source.version : undefined;
        const result = await api('v1/agent/materials/' + source.ref_id + (version ? '?version=' + version : ''));
        if (!cancelled) setDetail(result);
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [source]);

  const sourceParts =
    detail && source.ref_type === 'artifact'
      ? detail.parts.filter((part: Data) =>
          source.anchor_id ? part.ref.anchor_id === source.anchor_id : !part.is_paragraph,
        )
      : [];

  return (
    <dialog ref={dialog} className="material-picker" onCancel={close}>
      <div className="tools">
        <strong>{detail?.title || pick('引用来源', 'Reference source')}</strong>
        <button type="button" onClick={close}>
          {pick('关闭', 'Close')}
        </button>
      </div>
      {loading ? (
        <p>{pick('读取中…', 'Loading…')}</p>
      ) : error ? (
        <p role="alert">{error}</p>
      ) : detail ? (
        <>
          <strong>v{detail.version}</strong>
          {source.ref_type === 'attachment' ? (
            <p>
              {detail.images.find(
                (i: Data) => i.ref.version === source.version && i.ref.anchor_id === source.anchor_id,
              )?.ref.anchor_id || pick('材料不可用', 'Unavailable')}
            </p>
          ) : sourceParts.length && (!source.anchor_id || sourceParts.length === 1) ? (
            sourceParts.map((p: Data) => <p key={p.ref.anchor_id}>{p.preview}</p>)
          ) : (
            <p>{pick('材料不可用', 'Unavailable')}</p>
          )}
        </>
      ) : null}
    </dialog>
  );
}

export const MentionMenu = forwardRef<
  MentionMenuHandle,
  {
    anchorRef: RefObject<HTMLElement | null>;
    current?: string;
    currentTitle?: string;
    query?: string;
    inlineSearch?: boolean;
    choose: (selection: Selection) => void;
    close: () => void;
  }
>(function MentionMenu({ anchorRef, current, currentTitle, query, inlineSearch = false, choose, close }, ref) {
  const { pick } = useI18n();
  const rootRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const [boxStyle, setBoxStyle] = useState<CSSProperties>({});
  const [library, setLibrary] = useState<Data[]>([]);
  const [cursor, setCursor] = useState<string>();
  const [detail, setDetail] = useState<Data>();
  const [loading, setLoading] = useState(true);
  const [pickingId, setPickingId] = useState('');
  const [error, setError] = useState('');
  const [localQuery, setLocalQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);

  const effectiveQuery = (inlineSearch ? localQuery : query || '').trim().toLowerCase();

  async function loadLibrary(next?: string) {
    setLoading(true);
    setError('');
    try {
      const page = await api('v1/artifacts' + (next ? '?cursor=' + encodeURIComponent(next) : ''));
      setLibrary((previous) => {
        const items = new Map((next ? previous : []).map((item) => [item.artifact_id, item]));
        for (const item of page.items) items.set(item.artifact_id, item);
        return Array.from(items.values());
      });
      setCursor(page.next_cursor && page.next_cursor !== next ? page.next_cursor : undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function openDetail(id: string, version?: number) {
    setLoading(true);
    setError('');
    try {
      const result = await api('v1/agent/materials/' + id + (version ? '?version=' + version : ''));
      setDetail(result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function quickPick(id: string) {
    setPickingId(id);
    setError('');
    try {
      const result = await api('v1/agent/materials/' + id);
      if (result.parts?.length) {
        choose({
          ref: result.ref,
          label: `${result.title} · v${result.version} · ${pick('全文', 'Full text')}`,
        });
        close();
      } else {
        setDetail(result);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPickingId('');
    }
  }

  useLayoutEffect(() => {
    function place() {
      const rect = anchorRef.current?.getBoundingClientRect();
      if (!rect) return;
      const width = Math.min(520, Math.max(240, rect.width));
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
      const bottom = Math.max(12, window.innerHeight - rect.top + 8);
      const maxHeight = Math.max(180, rect.top - 20);
      setBoxStyle({ left, bottom, width, maxHeight });
    }
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [anchorRef]);

  useEffect(() => {
    void loadLibrary();
    if (inlineSearch) {
      searchRef.current?.focus();
    }
  }, []);

  useEffect(() => {
    function handleOutside(event: MouseEvent) {
      const target = event.target as Node | null;
      if (!target || !rootRef.current) return;
      if (rootRef.current.contains(target)) return;
      if (target instanceof Element && target.closest('[data-mention-anchor]')) return;
      close();
    }
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, [close]);

  const options = useMemo<MentionOption[]>(() => {
    const items: MentionOption[] = [];
    if (current) {
      const title = currentTitle || pick('当前产物', 'Current artifact');
      if (
        !effectiveQuery ||
        title.toLowerCase().includes(effectiveQuery) ||
        pick('当前产物', 'current artifact').toLowerCase().includes(effectiveQuery)
      ) {
        items.push({
          key: '__current__',
          id: current,
          title: pick('当前产物', 'Current artifact'),
          badge: currentTitle && currentTitle !== pick('当前产物', 'Current artifact') ? currentTitle : undefined,
        });
      }
    }
    for (const item of library) {
      const title = String(item.title || '');
      if (!effectiveQuery || title.toLowerCase().includes(effectiveQuery)) {
        items.push({
          key: item.artifact_id,
          id: item.artifact_id,
          title,
        });
      }
    }
    return items;
  }, [current, currentTitle, library, effectiveQuery, pick]);

  useEffect(() => {
    setActiveIndex(0);
  }, [effectiveQuery, detail?.ref?.ref_id]);

  useImperativeHandle(
    ref,
    () => ({
      onKeyDown(key: string) {
        if (key === 'Escape') {
          if (detail) {
            setDetail(undefined);
          } else {
            close();
          }
          return true;
        }
        if (detail || !options.length) return false;
        if (key === 'ArrowDown') {
          setActiveIndex((i) => (i + 1) % options.length);
          return true;
        }
        if (key === 'ArrowUp') {
          setActiveIndex((i) => (i - 1 + options.length) % options.length);
          return true;
        }
        if (key === 'Enter') {
          const picked = options[activeIndex];
          if (picked) {
            void quickPick(picked.id);
            return true;
          }
        }
        return false;
      },
    }),
    [activeIndex, close, detail, options],
  );

  const selectFromDetail = (itemRef: Data, label: string) => {
    choose({ ref: itemRef, label: `${detail?.title} · v${detail?.version} · ${label}` });
    close();
  };

  return (
    <div
      ref={rootRef}
      className="mention-popover"
      style={boxStyle}
      role="dialog"
      aria-label={pick('引用已有资源', 'Reference saved resources')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault();
          if (detail) setDetail(undefined);
          else close();
        }
      }}
    >
      <div className="mention-header">
        <strong>
          {detail
            ? detail.title
            : pick('引用已有资源', 'Reference saved resources')}
        </strong>
        {!detail && (
          <span className="mention-tip">
            {pick('点击直接引用全文，或展开选片段', 'Click to attach full text, or expand for parts')}
          </span>
        )}
        <button type="button" className="mention-close" onClick={close} aria-label={pick('关闭', 'Close')}>
          ×
        </button>
      </div>

      {!detail && inlineSearch && (
        <input
          ref={searchRef}
          type="search"
          className="mention-search"
          value={localQuery}
          onChange={(e) => setLocalQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter') {
              if (options.length) {
                e.preventDefault();
                if (e.key === 'ArrowDown') setActiveIndex((i) => (i + 1) % options.length);
                else if (e.key === 'ArrowUp') setActiveIndex((i) => (i - 1 + options.length) % options.length);
                else if (e.key === 'Enter' && options[activeIndex]) void quickPick(options[activeIndex].id);
              }
            }
          }}
          placeholder={pick('搜索课件、教案或批改记录…', 'Search lessons, plans or grading…')}
        />
      )}

      {loading ? (
        <p className="mention-empty">{pick('读取中…', 'Loading…')}</p>
      ) : error ? (
        <p className="mention-empty" role="alert">
          {error}
        </p>
      ) : !detail ? (
        <div className="mention-list" role="listbox">
          {options.map((opt, idx) => (
            <div
              key={opt.key}
              className={`mention-row${idx === activeIndex ? ' active' : ''}`}
              role="option"
              aria-selected={idx === activeIndex}
              onMouseEnter={() => setActiveIndex(idx)}
            >
              <button
                type="button"
                className="mention-item"
                disabled={Boolean(pickingId)}
                onClick={() => void quickPick(opt.id)}
              >
                <span className="mention-at" aria-hidden="true">@</span>
                <span className="mention-title">{opt.title}</span>
                {opt.badge && <small className="mention-badge">{opt.badge}</small>}
                {pickingId === opt.id && (
                  <small className="mention-badge">{pick('载入中…', 'Loading…')}</small>
                )}
              </button>
              <button
                type="button"
                className="mention-expand"
                disabled={Boolean(pickingId)}
                aria-label={pick(`选择 ${opt.title} 的版本或片段`, `Choose version or part of ${opt.title}`)}
                onClick={() => void openDetail(opt.id)}
              >
                {pick('选片段', 'Parts')} ▸
              </button>
            </div>
          ))}
          {cursor && (
            <button type="button" className="mention-more" onClick={() => void loadLibrary(cursor)}>
              {pick('加载更多', 'Load more')}
            </button>
          )}
          {!options.length && (
            <p className="mention-empty">
              {effectiveQuery
                ? pick('没有匹配的已保存资源', 'No matching saved resources')
                : pick('暂无已保存的资源', 'No saved resources yet')}
            </p>
          )}
        </div>
      ) : (
        <div className="mention-detail">
          <div className="mention-detail-bar">
            <button type="button" className="mention-back" onClick={() => setDetail(undefined)}>
              ← {pick('返回列表', 'Back')}
            </button>
            <select
              aria-label={pick('材料版本', 'Material version')}
              value={detail.version}
              onChange={(e) => void openDetail(detail.ref.ref_id, Number(e.target.value))}
            >
              {detail.versions.map((v: number) => (
                <option key={v} value={v}>
                  v{v}
                </option>
              ))}
            </select>
          </div>
          <div className="mention-list">
            {!!detail.parts.length && (
              <button
                type="button"
                className="mention-part-btn full"
                onClick={() => selectFromDetail(detail.ref, pick('全文', 'Full text'))}
              >
                {pick('引用全文', 'Reference full text')}
              </button>
            )}
            {detail.parts.map((part: Data) => (
              <button
                type="button"
                className="mention-part-btn"
                key={part.ref.anchor_id}
                onClick={() => selectFromDetail(part.ref, part.preview.slice(0, 24))}
              >
                {part.preview}
              </button>
            ))}
            {detail.images.map((img: Data) => (
              <button
                type="button"
                className="mention-part-btn"
                key={img.page}
                onClick={() => selectFromDetail(img.ref, pick('原图', 'Image') + img.page)}
              >
                {pick('原图', 'Image')} {img.page}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
});
