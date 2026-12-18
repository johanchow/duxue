import Image from 'next/image';
import { useI18n } from '../../i18n';
import { LessonPreview } from './LessonPreview';

export function GeometryLesson() {
  const { pick } = useI18n();
  return (
    <div className="geometry">
      <LessonPreview
        className="preview-lesson"
        example="pyramid"
        title={pick('高考数学 · 原课件', 'Original lesson · Chinese')}
      >
        <Image
          src="/examples/pyramid.webp"
          alt={pick('四棱锥课件第 10 步截图', 'Step 10 of the original lesson')}
          width={1250}
          height={770}
          unoptimized
        />
        <span>{pick('打开原课件', 'Open lesson')} ↗</span>
      </LessonPreview>
    </div>
  );
}
