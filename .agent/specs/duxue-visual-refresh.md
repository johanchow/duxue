---
slug: duxue-visual-refresh
created: 2026-12-16T15:52:49Z
status: awaiting_acceptance
---

# 读学 Web 与 App 视觉升级

## 目标

按[产品目标](../../docs/product/ARCHITECTURE.md)和[前端分层](../../docs/technical/ARCHITECTURE-frontend.md)，让学生容易回到纸面，家长快速辨认事实与未知，教师在对话和课件间连续工作。保留现有路由、数据协议、角色权限和交互流程。

## 验收标准

- [x] 同一组示例内容呈现暖白靛蓝、雾白松石、纯白深蓝三套六屏对照，比较中文阅读、状态区分和操作辨识度。默认以暖白靛蓝实施，只交付一套生产主题。
- [x] 官网首屏能看清教学示例和主操作，登录、下载、语言切换可用。教师空态可直接发材料，课件分栏以内容为主，长对话、公式、切换版本、修订和全屏预览可用。
- [x] 学生首页默认安静，保留拍题、语音、可选挑战与收起恢复。答疑页中文、公式、图示层次清楚，长公式局部滚动。家长晚报区分作业与探索，证据和观察不足均可辨认，不凭空补结论。
- [x] 两端统一语义色、字阶、间距、圆角和焦点状态。普通正文对比度至少 4.5:1，状态不单靠颜色。Web 390/1440px、App 窄屏及放大文字无关键操作遮挡，键盘焦点可见，减少动效时无装饰动画。
- [x] 玻璃限于悬浮控件，降级后文字与操作完整。记录真机、WebView、WebGL2 和滚动性能验证条件及结果，未验证的真折射不上默认路径。
- [x] 双端回归通过，交付六屏前后截图、测试结果与设备验证边界，等待人工验收。

## 实现计划

1. 保存现状截图，用固定脱敏样例制作可比较的预览。按阅读与操作可用性记录选择。新增设计约定归 docs/technical/，两端复用语义与角色，不复制业务逻辑。
2. Web 先读本地 Next.js 样式指南。扩展 duxue-web/src/style.css、home.css、ui/，逐步应用到 Landing.tsx、Workspace.tsx、Artifact.tsx。按需引入 Tailwind v4、shadcn、Lucide、Motion，隔离全局重置并复测 Markdown、KaTeX 和打印。
3. App 在 duxue-app/lib/shared/ 与应用主题集中样式，应用到 features/day_story_pages.dart、shared/voice_composer.dart、shared/renderers/chat_markdown.dart 和 features/evening_report_card.dart。保留语音组件结构与状态机。
4. 官网导航与 App 悬浮条先实现实体和磨砂，再隔离验证高级折射。检查低性能回退、减少动效、课件触控及长列表。首批聚焦浅色六屏，预留深色语义，完整深色主题与其他页面后续覆盖。
5. Web 用 .nvmrc 的 Node 22.21.1 和 npm，补 tests/ 入口与浏览器断言，跑 npm test、npm run build、npm run test:browser。App 用 .flutter-version 的 Flutter 3.47.7，补 test/ 组件与截图回归，跑 flutter analyze、flutter test。涉及原生变更另验目标平台构建与真机桥接。

## 实现清单

- [x] 基线截图、三套六屏对照与主题取舍
- [x] 双端视觉规范和基础组件
- [x] 官网、教师工作台与课件分栏
- [x] 学生首页、数学答疑与家长晚报
- [x] Web 磨砂降级、减少动效与 App 大字布局回归
- [x] 小米 13 Chrome 首屏和手势折射验证
- [x] 原生 App 专注按钮真机显示检查，WebView 不叠玻璃
- [ ] 原生性能量测
- [x] 自动化测试、截图与差异审查
- [ ] 用户验收


## 本轮验证

用户已选 A。[六屏对照](../previews/review.html)使用 Chrome 和 Flutter 测试夹具，App 截图为 390×844，另验 360×720、1.5 倍文字。Web 使用 Node 22.21.1，23 项单测、生产构建、浏览器认证、工作台、互动舞台与连讲队列通过。Flutter 3.47.7 静态分析及 240 项测试通过。Android debug APK 构建通过。

## 第二轮

用户要求重新组织官网叙事并接入实时折射。首屏从孩子的思考出发，月相实验、晚报与课件试做分场景展开。[桌面开启](../previews/after/moon.png) · [关闭](../previews/after/plain.png) · [月相实验](../previews/after/phase3.png) · [小米 13 Chrome](../previews/after/xiaomi13-web.png) · [真机拖动后](../previews/after/xiaomi13-drag.png)。Flutter 已接入[渲染与回退](../../docs/technical/ARCHITECTURE-frontend.md#液态玻璃与降级)，独立预览包重装成功。[小米 13 原生截图](../previews/after/xiaomi13-native.png)显示玻璃按钮。日志确认 Impeller Vulkan，未见 FakeGlass 降级信息。按钮仅上沿接近书页，折射较淡。

## 第三轮 · 学生安静首页

- [x] 透明矢量图替换大幅月球插画，保持专注按钮材质与操作。用户选定 C「山间日出」，正式首页固定展示该插画，保留专注挑战按钮。
- [x] 系统状态栏与底部导航延续整页背景。小米 13 真机验证[三款截图](../previews/quiet-home.html)，保留现有调试版。
- [x] 新增系统栏颜色与安全区回归。Flutter 静态分析、241 项测试与 Android debug 构建通过。

## 第四轮 · 官网展示现有能力

- [x] [首屏](../previews/after/seasons-home.png)与 App 同色，明确伴学答疑、备课与批改。按[孩子](../previews/after/seasons-lab.png)、[老师](../previews/after/seasons-lesson.png)、[家长](../previews/after/seasons-family.png)排列。
- [x] [打开原课件](../previews/after/seasons-actual.png)使用产品的 MathStageHost。来源见[官网样例](../../duxue-web/README.md#官网样例)。
- [x] 23 项单测、生产构建、Chrome 三组浏览器回归通过。小米 13 真机复核[首屏](../previews/after/seasons-phone.png)、[四季问答](../previews/after/seasons-phone-experiment.png)和课件[拖动前](../previews/after/seasons-phone-start.png)与[拖动后](../previews/after/seasons-phone-rotated.png)。
- [ ] 待用户确认视觉。

## 第五轮 · 首屏价值主张与分层滚动

- [x] [首屏](../previews/after/cascade-home.png)说明产品类型、愿景及三类用户的具体交付。用[滚动过渡](../previews/after/cascade-flow.png)连接[孩子答疑](../previews/after/cascade-lab.png)、[教师课件](../previews/after/cascade-lesson.png)和[家长晚报](../previews/after/cascade-family.png)。
- [x] 收起冗长的对话补充文字和题干，保留[原始互动课件](../previews/after/cascade-actual.png)与完整操作。
- [ ] 新版待真机复核及用户视觉验收。

## 第六轮 · 山间日出与玻璃 Demo

- [x] [WebGL2 开启](../previews/after/dawn-home.png)与[关闭](../previews/after/dawn-plain.png)共用同一片分层山景，首屏两枚入口与角色导航保留原有语义。
- [x] [App 组件预览](../previews/after/dawn-app.png)验证山间日出布局与实色回退。Flutter 静态分析、242 项测试及 Android debug 构建通过。
- [x] 小米 13 上更新独立预览包，[专注挑战按钮](../previews/after/side-app.png)呈现玻璃效果。日志确认 Impeller Vulkan。
- [x] 按指定文案更新[官网首屏](../previews/after/side-home.png)。[小米 13 Chrome](../previews/after/side-mobile.png)实测页面宽度与视口同为 392 CSS 像素，三个玻璃控件均已绘制。
- [ ] 等待视觉验收后再决定是否扩展至其他组件。
- [x] [官网飞鸟](../previews/after/flight.png)移除山景视差。桌面 Chrome 实测从第 3 秒到第 7.4 秒移动鼠标后山景和太阳像素一致，飞鸟画面持续变化。开启减少动效后两层均静止。
- [x] 官网采用 [B 版全宽山景](../previews/after/wide-home.png)，[小米 13 Chrome](../previews/after/wide-mobile.png) 实测保留上文下图，页面无横向溢出。
