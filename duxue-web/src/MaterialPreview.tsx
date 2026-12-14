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

export function ImagePreview({ src, alt }: { src: string; alt: string }) {
  const { pick } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const [previewing, setPreviewing] = useState(false);
  return (
    <>
      <button type="button" className="image-preview" aria-label={pick('放大' + alt, 'Zoom ' + alt)}
        onClick={() => {
          setPreviewing(true);
          dialog.current?.showModal();
        }}>
        <img src={src} alt={alt} />
      </button>
      <dialog ref={dialog} className="preview-dialog" aria-label={alt} onClose={() => setPreviewing(false)}>
        <form method="dialog"><button>{pick('关闭预览', 'Close')}</button></form>
        {previewing && <img src={src} alt={alt} />}
      </dialog>
    </>
  );
}
