import { useState } from 'react';
import { Rich } from '../Rich';
import type { ArtifactBlock } from '../../api/artifact-block';
import { verificationLabels } from '../../workbench';

type Props = {
  block: ArtifactBlock;
  mediaMessage?: string;
  busy: boolean;
  reviewFilter: string;
  setPage: (page: number) => void;
  continueFrom: (block: ArtifactBlock, course: boolean) => void;
};
function BlockImage({
  src,
  alt,
  fallback,
}: {
  src: string;
  alt: string;
  fallback: string;
}) {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <p>{fallback}</p>
  ) : (
    <img
      src={src}
      alt={alt}
      onError={() => setFailed(true)}
      style={{
        maxWidth: '100%',
        height: 'auto',
        display: 'block',
        margin: '0 auto',
      }}
    />
  );
}

function attribution(source?: string) {
  if (!source) return;
  try {
    const url = new URL(source);
    if (url.protocol === 'https:' || url.protocol === 'http:') return url;
  } catch {
    // Legacy resources can contain incomplete attribution.
  }
}

export function BlockRenderer(props: Props) {
  const {
    block: b,
    mediaMessage,
    busy,
    setPage,
    continueFrom,
    reviewFilter,
  } = props;
  function content() {
    switch (b.kind) {
      case 'audio_asset':
        return (
          <figure className="creative-audio">
            <strong>{b.title || '朗读音频'}</strong>
            {b.data_url ? (
              <div className="creative-audio-controls">
                <audio key={b.data_url} controls preload="metadata" src={b.data_url} aria-label={b.title || '朗读音频'} />
                <a
                  href={b.data_url.startsWith('/api/') ? b.data_url + (b.data_url.includes('?') ? '&' : '?') + 'download=true' : b.data_url}
                  download={b.data_url.startsWith('data:') ? (b.title || '朗读音频') + '.mp3' : undefined}
                >
                  下载 MP3
                </a>
              </div>
            ) : (
              <p>音频暂不可用</p>
            )}
            {b.caption && <figcaption>{b.caption}</figcaption>}
          </figure>
        );
      case 'diagram':
        return (
          <figure className="creative-diagram">
            {!b.source?.trim() ? (
              <p>结构图暂不可用</p>
            ) : (b.format || 'svg') === 'svg' ? (
              <BlockImage
                key={b.source}
                src={
                  'data:image/svg+xml;charset=utf-8,' +
                  encodeURIComponent(b.source)
                }
                alt={b.title || b.caption || '结构图'}
                fallback="结构图暂不可用"
              />
            ) : (
              <pre>{b.source}</pre>
            )}
            {(b.caption || b.title) && (
              <figcaption>{b.caption || b.title}</figcaption>
            )}
          </figure>
        );
      case 'photo':
      case 'illustration':
      case 'image_asset': {
        const source =
          b.kind === 'photo' ? attribution(b.source_url) : undefined;
        return (
          <figure className="creative-diagram">
            {b.data_url ? (
              <BlockImage
                key={b.data_url}
                src={b.data_url}
                alt={b.caption || '配图'}
                fallback={b.kind === 'photo' ? '照片暂不可用' : '图片暂不可用'}
              />
            ) : (
              <p>
                {b.kind === 'photo'
                  ? '照片暂不可用'
                  : mediaMessage || b.note || '图片素材待生成'}
              </p>
            )}
            {b.caption && <figcaption>{b.caption}</figcaption>}
            {b.kind === 'photo' && (source || b.source_title) && (
              <small>
                来源　
                {source ? (
                  <a href={source.href} target="_blank" rel="noreferrer">
                    {b.source_title?.trim() || source.hostname}
                  </a>
                ) : (
                  b.source_title
                )}
              </small>
            )}
          </figure>
        );
      }
      case 'markdown':
      case 'teaching_notes':
        return <Rich text={b.text} />;
      case 'grading_item':
      case 'variant_question':
        return (
          <>
            {b.label && (
              <strong className="printonly">
                {b.page ? '第 ' + b.page + ' 页 · ' : ''}
                {b.label}
              </strong>
            )}
            {b.page && (
              <button onClick={() => setPage(b.page!)}>
                第 {b.page} 页 · {b.label}
              </button>
            )}
            <Rich text={b.stem} />
            {b.student_answer && <p>学生作答　{b.student_answer}</p>}
            {verificationLabels[b.status ?? ''] && (
              <span className="status-badge" data-status={b.status}>
                {verificationLabels[b.status ?? '']}
              </span>
            )}
            {(b.score_earned != null || b.score_possible != null) && (
              <p>
                得分　{b.score_earned ?? '—'} / {b.score_possible ?? '—'}
              </p>
            )}
            <Rich text={b.explanation} />
            {b.reference_answers &&
              Object.keys(b.reference_answers).length > 0 && (
                <>
                  <div className="print-answer">
                    <strong>参考答案</strong>
                    <Rich
                      text={Object.values(b.reference_answers).join('；')}
                    />
                  </div>
                  <details className="answers">
                    <summary>参考答案</summary>
                    <Rich
                      text={Object.values(b.reference_answers).join('；')}
                    />
                  </details>
                </>
              )}
            {b.kind === 'grading_item' &&
              (b.status === 'incorrect' || b.status === 'partial') &&
              b.stem && (
              <div className="tools">
                <button disabled={busy} onClick={() => continueFrom(b, true)}>
                  制作讲解课件
                </button>
                <button disabled={busy} onClick={() => continueFrom(b, false)}>
                  生成巩固题
                </button>
              </div>
            )}
          </>
        );
      case 'unknown':
        return <p>当前版本暂不支持此内容</p>;
    }
  }
  return (
    <article
      className={
        reviewFilter && (!('status' in b) || b.status !== reviewFilter)
          ? 'filtered-question'
          : undefined
      }
    >
      {b.heading && <h3>{b.heading}</h3>}
      {content()}
    </article>
  );
}
