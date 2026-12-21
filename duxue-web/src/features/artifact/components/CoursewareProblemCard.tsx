import { useEffect, useState } from 'react';
import { api } from '../../../api';
import { ImagePreview } from '../../../MaterialPreview';
import { Rich } from '../../../renderers/Rich';
import { useI18n } from '../../../i18n';
import type { ProblemCardModel } from '../problemCardModel';

export function CoursewareProblemCard({
  coursewareId,
  model,
  isDrafting,
}: {
  coursewareId: string;
  model: ProblemCardModel;
  isDrafting: boolean;
}) {
  const { pick } = useI18n();
  const [expanded, setExpanded] = useState<boolean>(isDrafting || model.photoCount > 0);
  const [showSolution, setShowSolution] = useState<boolean>(isDrafting && model.hasVerifiedSolution);
  const [photos, setPhotos] = useState<string[]>([]);
  const [photoError, setPhotoError] = useState<string>('');
  const [loadedFor, setLoadedFor] = useState<string>('');

  useEffect(() => {
    setPhotos([]);
    setPhotoError('');
    setLoadedFor('');
    setExpanded(isDrafting || model.photoCount > 0);
  }, [coursewareId, model.photoCount]);

  useEffect(() => {
    if (isDrafting && model.hasVerifiedSolution) {
      setShowSolution(true);
    }
  }, [isDrafting, model.hasVerifiedSolution]);

  useEffect(() => {
    if (!expanded || model.photoCount <= 0 || loadedFor === coursewareId) return;
    let live = true;
    api(`guardian/courseware/${coursewareId}/photos`)
      .then((res) => {
        if (!live) return;
        const list = Array.isArray(res?.photos)
          ? res.photos.filter((item: unknown): item is string => typeof item === 'string' && item.length > 0)
          : [];
        setPhotos(list);
        setLoadedFor(coursewareId);
      })
      .catch(() => {
        if (!live) return;
        setPhotoError(pick('原题图片暂不可用或已过期。', 'Original photo is unavailable or expired.'));
        setLoadedFor(coursewareId);
      });
    return () => {
      live = false;
    };
  }, [expanded, model.photoCount, coursewareId, loadedFor, pick]);

  return (
    <section
      className="courseware-problem-card"
      aria-label={pick('原题与原图', 'Original problem')}
      style={{
        border: '1px solid var(--border, #e2e8f0)',
        borderRadius: '12px',
        background: 'var(--surface, #fff)',
        padding: '10px 14px',
        marginBottom: '10px',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '8px',
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <strong style={{ fontSize: '13px' }}>{pick('原题对照', 'Original Problem')}</strong>
          {model.photoCount > 0 && (
            <span style={{ fontSize: '12px', color: 'var(--muted, #64748b)' }}>
              {pick(`原图 ${model.photoCount} 张`, `${model.photoCount} photo(s)`)}
            </span>
          )}
          {model.subquestions.length > 0 && (
            <span style={{ fontSize: '12px', color: 'var(--muted, #64748b)' }}>
              {pick(`共 ${model.subquestions.length} 小问`, `${model.subquestions.length} parts`)}
            </span>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          {model.hasVerifiedSolution && (
            <button
              type="button"
              aria-expanded={showSolution}
              onClick={() => setShowSolution((on) => !on)}
              style={{ fontSize: '12px' }}
            >
              {showSolution
                ? pick('收起已核验结论', 'Hide Verified Answer')
                : pick('查看已核验结论', 'View Verified Answer')}
            </button>
          )}
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((on) => !on)}
            style={{ fontSize: '12px' }}
          >
            {expanded ? pick('收起原题', 'Collapse') : pick('展开原题', 'Expand')}
          </button>
        </div>
      </div>

      {expanded && (
        <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {photos.length > 0 && (
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              {photos.map((b64, idx) => (
                <div key={idx} style={{ maxWidth: '220px' }}>
                  <ImagePreview
                    src={`data:image/jpeg;base64,${b64}`}
                    alt={pick(`原题图片 ${idx + 1}`, `Original photo ${idx + 1}`)}
                  />
                </div>
              ))}
            </div>
          )}
          {photoError && (
            <p style={{ margin: 0, fontSize: '12px', color: 'var(--muted, #64748b)' }}>{photoError}</p>
          )}
          {model.stemText && (
            <div style={{ fontSize: '13px', lineHeight: 1.6 }}>
              <Rich text={model.stemText} />
            </div>
          )}
          {model.subquestions.length > 0 && (
            <ol style={{ margin: 0, paddingLeft: '18px', fontSize: '13px', lineHeight: 1.6 }}>
              {model.subquestions.map((sq) => (
                <li key={sq.id}>
                  <strong>{sq.label}</strong>
                  {sq.goal ? `：${sq.goal}` : ''}
                </li>
              ))}
            </ol>
          )}
        </div>
      )}

      {showSolution && model.hasVerifiedSolution && (
        <div
          role="region"
          aria-label={pick('已核验解析结论', 'Verified solution summary')}
          style={{
            marginTop: '10px',
            padding: '8px 12px',
            borderRadius: '8px',
            background: '#f0fdf4',
            borderLeft: '3px solid #16a34a',
            fontSize: '13px',
            lineHeight: 1.6,
          }}
        >
          <strong style={{ display: 'block', marginBottom: '4px', color: '#166534' }}>
            {isDrafting
              ? pick('独立求解已核验（动画制作中，可先阅读结论）', 'Verified solution ready while stage renders')
              : pick('独立求解已核验结论', 'Verified solution')}
          </strong>
          {model.summaryAnswer && <Rich text={model.summaryAnswer} />}
        </div>
      )}
    </section>
  );
}
