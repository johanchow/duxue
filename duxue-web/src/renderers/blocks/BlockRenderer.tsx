import { useState } from 'react';
import { Rich } from '../Rich';
import type { ArtifactBlock } from '../../api/artifact-block';
import { useI18n } from '../../i18n';
import { getVerificationLabels } from '../../workbench';

type Props = {
  block: ArtifactBlock;
  mediaMessage?: string;
  busy: boolean;
  reviewFilter: string;
  setPage: (page: number) => void;
  continueFrom: (block: ArtifactBlock, course: boolean) => void;
  onOpenStage?: (ref: { artifact_id: string; version: number; title?: string }) => void;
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
  const { locale, pick } = useI18n();
  const [failedAudio, setFailedAudio] = useState<string>();
  const verificationLabels = getVerificationLabels(locale);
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
      case 'stage_ref':
        return (
          <div className="creative-audio">
            <strong>{b.title || pick('内嵌互动舞台', 'Embedded Interactive Stage')}</strong>
            {b.available && b.artifact_id && b.version ? (
              <div className="creative-audio-controls">
                <span>{pick(`版本 v${b.version}`, `Version v${b.version}`)}</span>
                {props.onOpenStage && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      props.onOpenStage?.({
                        artifact_id: b.artifact_id!,
                        version: b.version!,
                        title: b.title,
                      })
                    }
                  >
                    {pick('打开互动演示', 'Open Stage')}
                  </button>
                )}
              </div>
            ) : (
              <p>{pick('关联的互动舞台暂不可用', 'Linked interactive stage unavailable')}</p>
            )}
          </div>
        );
      case 'audio_asset':
        return (
          <figure className="creative-audio">
            <strong>{b.title || pick('朗读音频', 'Audio')}</strong>
            {b.data_url && failedAudio !== b.data_url ? (
              <div className="creative-audio-controls">
                <audio key={b.data_url} controls preload="none" src={b.data_url}
                  onError={() => setFailedAudio(b.data_url)}
                  aria-label={b.title || pick('朗读音频', 'Audio')} />
                <a
                  href={b.data_url.startsWith('/api/') ? b.data_url + (b.data_url.includes('?') ? '&' : '?') + 'download=true' : b.data_url}
                  download={b.data_url.startsWith('data:') ? (b.title || pick('朗读音频', 'audio')) + '.mp3' : undefined}
                >
                  {pick('下载 MP3', 'Download MP3')}
                </a>
              </div>
            ) : (
              <p>{pick('音频暂不可用', 'Audio unavailable')}</p>
            )}
            {b.caption && <figcaption>{b.caption}</figcaption>}
          </figure>
        );
      case 'diagram':
        return (
          <figure className="creative-diagram">
            {!b.source?.trim() ? (
              <p>{pick('结构图暂不可用', 'Diagram unavailable')}</p>
            ) : (b.format || 'svg') === 'svg' ? (
              <BlockImage
                key={b.source}
                src={
                  'data:image/svg+xml;charset=utf-8,' +
                  encodeURIComponent(b.source)
                }
                alt={b.title || b.caption || pick('结构图', 'Diagram')}
                fallback={pick('结构图暂不可用', 'Diagram unavailable')}
              />
            ) : (
              <pre>{b.source}</pre>
            )}
            {(b.caption || b.title) && (
              <figcaption>{b.caption || b.title}</figcaption>
            )}
          </figure>
        );
      case 'video_ref': {
        const source = attribution(b.source_url);
        return (
          <div className="video-ref-block">
            <p className="video-ref-title">
              <strong>{b.title || pick('参考教学视频', 'Reference Video')}</strong>
            </p>
            {(b.watch_guide || b.caption) && (
              <p className="video-ref-guide">{b.watch_guide || b.caption}</p>
            )}
            <p className="video-ref-source">
              {source ? (
                <a href={source.href} target="_blank" rel="noreferrer">
                  {pick('前往观看', 'Watch video')} · {b.source_domain?.trim() || source.hostname} ↗
                </a>
              ) : (
                <span>{pick('参考视频链接暂不可用', 'Video link unavailable')}</span>
              )}
            </p>
          </div>
        );
      }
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
                alt={b.caption || pick('配图', 'Image')}
                fallback={b.kind === 'photo' ? pick('照片暂不可用', 'Photo unavailable') : pick('图片暂不可用', 'Image unavailable')}
              />
            ) : (
              <p>
                {b.kind === 'photo'
                  ? pick('照片暂不可用', 'Photo unavailable')
                  : mediaMessage || b.note || pick('图片素材待生成', 'Image pending generation')}
              </p>
            )}
            {b.caption && <figcaption>{b.caption}</figcaption>}
            {b.kind === 'photo' && (source || b.source_title) && (
              <small>
                {pick('来源　', 'Source: ')}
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
            {b.page && (
              <button onClick={() => setPage(b.page!)}>
                {b.badge_no && <strong>#{b.badge_no} · </strong>}
                {pick(`第 ${b.page} 页 · ${b.label}`, `Page ${b.page} · ${b.label}`)}
              </button>
            )}
            <Rich text={b.stem} />
            {b.student_answer && <p>{pick('学生作答　', 'Student answer: ')}{b.student_answer}</p>}
            {verificationLabels[b.status ?? ''] && (
              <span className="status-badge" data-status={b.status}>
                {verificationLabels[b.status ?? '']}
              </span>
            )}
            {(b.score_earned != null || b.score_possible != null) && (
              <p>
                {pick('得分　', 'Score: ')}{b.score_earned ?? '—'} / {b.score_possible ?? '—'}
              </p>
            )}
            {b.status !== 'correct' && <Rich text={b.explanation} />}
            {b.reference_answers &&
              Object.keys(b.reference_answers).length > 0 && (
                  <details className="answers">
                    <summary>{pick('参考答案', 'Reference Answer')}</summary>
                    <Rich
                      text={Object.values(b.reference_answers).join('；')}
                    />
                  </details>
              )}
            {b.kind === 'grading_item' &&
              (b.status === 'incorrect' || b.status === 'partial') &&
              b.stem && (
              <div className="tools">
                <button disabled={busy} onClick={() => continueFrom(b, true)}>
                  {pick('制作讲解课件', 'Build Interactive Stage')}
                </button>
                <button disabled={busy} onClick={() => continueFrom(b, false)}>
                  {pick('生成巩固题', 'Generate Practice')}
                </button>
              </div>
            )}
          </>
        );
      case 'unknown':
        return <p>{pick('当前版本暂不支持此内容', 'This content block is not supported in this version.')}</p>;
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
