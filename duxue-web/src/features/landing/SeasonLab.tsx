import { useState } from 'react';
import { useI18n } from '../../i18n';
import { LessonPreview } from './LessonPreview';
import { Rich } from '../../renderers/Rich';

// Verbatim excerpts from the passed student journey adaptive-seasons-transfer.
// Each question and response belongs to the same turn. Never load student data here.
const turns = [
  [
    '我猜夏天更热是地球离太阳近，对吗？',
    '地球绕太阳的轨道接近圆形，最近约 1.47 亿公里，最远约 1.52 亿公里，相差只有约 3%。而且地球离太阳最近的时候在 1 月初，北半球正是冬天。',
    '地轴与轨道面垂线约成 23.5° 的夹角。夏天时，你所在的半球向太阳倾斜：\n- 阳光更接近垂直照射地面，同样一束光摊开的面积更小，单位面积得到的能量更多；\n- 白天更长，地面接收阳光的时间更久。',
  ],
  [
    '我懂了。',
    '太好了！那你可以用一句话总结一下：**季节冷热主要由什么决定？**',
    '如果想再验证一下，可以想想：南半球夏天的时候，北半球是什么季节？这能帮你确认“地轴倾斜”这个原因是否站得住。',
  ],
  [
    '如果距离是主要原因，两个半球应该一起变热，但实际季节相反，所以这个解释有问题。我还想知道光照角度的作用。',
    '阳光斜射时，同一束光要摊在更大的地面上，单位面积分到的能量就少；接近垂直照射时，能量集中在较小面积上，单位面积分到的能量就多。这就是“光照角度”的核心。',
    '用手电筒垂直照桌面，再斜着照同一块桌面，比较光斑大小和亮度：斜照时光斑更大、更暗，正说明能量被摊薄了。',
  ],
];

export function SeasonLab() {
  const { pick } = useI18n();
  const [index, setIndex] = useState(0);
  const [question, ...paragraphs] = turns[index];
  return (
    <section id="explore" className="chapter child-story">
      <div className="showcase-container story-pair">
        <div className="story-copy">
          <div className="story-label">01　 /　{pick('孩子 · 自主探索', 'STUDENTS · EXPLORATION')}</div>
          <h2>
            {pick('地球绕太阳转，', 'Earth orbits the Sun. ')}
            <br />
            {pick('为什么会有四季？', 'Why do seasons change?')}
          </h2>
          <p>{pick('把地轴倾角调到 0°，看看南北半球的白天有多长。', 'Set Earth’s tilt to 0° and compare daylight in both hemispheres.')}</p>
          <LessonPreview
            className="showcase-button"
            example="seasons"
            title={pick('学生作品 · 3D 四季实验', '3D seasons experiment · Chinese')}
          >
            {pick('打开 3D 四季实验', 'Explore seasons in 3D')} <span aria-hidden="true">↗</span>
          </LessonPreview>
        </div>
        <article className="dialogue" lang="zh-CN">
          <div className="panel-title">
            <b>{pick('测试对话节选', 'Student test transcript · Chinese')}</b>
            <span>0{index + 1} / 03</span>
          </div>
          <div className="seasons">
            {[
              pick('提出猜想', 'Hypothesis'),
              pick('换个角度', 'Follow-up'),
              pick('动手验证', 'Experiment'),
            ].map((label, i) => (
              <button key={label} aria-pressed={i === index} onClick={() => setIndex(i)}>
                {label}
              </button>
            ))}
          </div>
          <div aria-live="polite" className="transcript">
            <div className="student-question">{question}</div>
            <b>知芽</b>
            <Rich text={index === 0 ? paragraphs[0] : paragraphs[1]} />
            <details key={index} className="more-answer">
              <summary>{pick('更多回答', 'More from this reply')}</summary>
              <Rich text={index === 0 ? paragraphs[1] : paragraphs[0]} />
            </details>
          </div>
        </article>
      </div>
    </section>
  );
}
