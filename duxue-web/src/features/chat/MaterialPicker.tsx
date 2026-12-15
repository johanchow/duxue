import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import type { Data } from '../../api/resources';
import { useI18n } from '../../i18n';

export type Selection = { label: string; ref: Data };

export function MaterialPicker({ current, choose, close, source }: {
  current?: string;
  choose?: (selection: Selection) => void;
  close: () => void;
  source?: Data;
}) {
  const { pick } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const [library, setLibrary] = useState<Data[]>([]);
  const [cursor, setCursor] = useState<string>();
  const [detail, setDetail] = useState<Data>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  async function load(id?: string, version?: number, next?: string) {
    setLoading(true);
    setError('');
    try {
      if (id) {
        const result = await api('v1/agent/materials/' + id + (version ? '?version=' + version : ''));
        setDetail(result);
      } else {
        const page = await api('v1/artifacts' + (next ? '?cursor=' + encodeURIComponent(next) : ''));
        setLibrary(previous => {
          const items = new Map((next ? previous : []).map(item => [item.artifact_id, item]));
          for (const item of page.items) items.set(item.artifact_id, item);
          return Array.from(items.values());
        });
        setCursor(page.next_cursor && page.next_cursor !== next ? page.next_cursor : undefined);
        setDetail(undefined);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    dialog.current?.showModal();
    void load(source?.ref_id, source?.ref_type === 'artifact' ? source.version : undefined);
  }, []);
  const select = (ref: Data, label: string) => {
    choose?.({ ref, label: detail?.title + ' · v' + detail?.version + ' · ' + label });
    close();
  };
  const sourceParts = source && detail && source.ref_type === 'artifact'
    ? detail.parts.filter((part: Data) => source.anchor_id
        ? part.ref.anchor_id === source.anchor_id : !part.is_paragraph)
    : [];
  return <dialog ref={dialog} className="material-picker" onCancel={close}>
    <div className="tools">
      <strong>{detail?.title || pick('引用材料', 'Reference material')}</strong>
      <button type="button" onClick={close}>{pick('关闭', 'Close')}</button>
    </div>
    {loading ? <p>{pick('读取中…', 'Loading…')}</p> : error ? <p role="alert">{error}</p> :
      !detail ? <>
        {current && <button type="button" onClick={() => load(current)}>{pick('当前产物', 'Current artifact')}</button>}
        {library.map(item => <button type="button" key={item.artifact_id} onClick={() => load(item.artifact_id)}>{item.title}</button>)}
        {cursor && <button type="button" onClick={() => load(undefined, undefined, cursor)}>{pick('加载更多', 'Load more')}</button>}
        {!current && !library.length && <p>{pick('暂无已保存的材料', 'No saved materials')}</p>}
      </> : source ? <>
        <strong>v{detail.version}</strong>
        {source.ref_type === 'attachment'
          ? <p>{detail.images.find((i: Data) => i.ref.version === source.version && i.ref.anchor_id === source.anchor_id)?.ref.anchor_id || pick('材料不可用', 'Unavailable')}</p>
          : sourceParts.length && (!source.anchor_id || sourceParts.length === 1)
            ? sourceParts.map((p: Data) => <p key={p.ref.anchor_id}>{p.preview}</p>)
            : <p>{pick('材料不可用', 'Unavailable')}</p>}
      </> : <>
        <div className="tools">
          <button type="button" onClick={() => setDetail(undefined)}>{pick('返回', 'Back')}</button>
          <select aria-label={pick('材料版本', 'Material version')} value={detail.version} onChange={e => load(detail.ref.ref_id, Number(e.target.value))}>
            {detail.versions.map((v: number) => <option key={v} value={v}>v{v}</option>)}
          </select>
        </div>
        {!!detail.parts.length && <button type="button" onClick={() => select(detail.ref, pick('全文', 'Full text'))}>{pick('引用全文', 'Reference full text')}</button>}
        {detail.parts.map((part: Data) => <button type="button" key={part.ref.anchor_id}
          onClick={() => select(part.ref, part.preview.slice(0, 24))}>{part.preview}</button>)}
        {detail.images.map((img: Data) => <button type="button" key={img.page}
          onClick={() => select(img.ref, pick('原图', 'Image') + img.page)}>{pick('原图', 'Image')} {img.page}</button>)}
      </>}
  </dialog>;
}
