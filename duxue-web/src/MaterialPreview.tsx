import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { useI18n } from './i18n';

export function FileThumbnail({ file }: { file: File }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  return url ? <img className="thumb" src={url} alt={file.name} /> : null;
}

export function ImagePreview({ src, alt, overlay }: { src: string; alt: string; overlay?: ReactNode }) {
  const { pick } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const [previewing, setPreviewing] = useState(false);
  return (
    <>
      <button type="button" className={overlay ? 'image-preview worksheet-image' : 'image-preview'} aria-label={pick('放大' + alt, 'Zoom ' + alt)}
        onClick={() => {
          setPreviewing(true);
          dialog.current?.showModal();
        }}>
        <img src={src} alt={alt} />
        {overlay}
      </button>
      <dialog ref={dialog} className="preview-dialog" aria-label={alt} onClose={() => setPreviewing(false)}>
        <form method="dialog"><button>{pick('关闭预览', 'Close')}</button></form>
        {previewing && <div className={overlay ? 'worksheet-image' : undefined}>
          <img src={src} alt={alt} />{overlay}
        </div>}
      </dialog>
    </>
  );
}
