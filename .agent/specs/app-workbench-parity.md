---
slug: app-workbench-parity
created: 2026-12-22T10:41:16Z
status: draft
---

# App 教学工作台与 Web 功能对齐

## 做什么 / 为什么
同一账号在 App 使用 Web 生成的产物，保留原版本、受众、审校与授权语义。沿用[前端分层](../../docs/technical/ARCHITECTURE-frontend.md)，不改变生成、核验、角色策略、默认模型调用或数据库结构。服务端业务改动仅限资源库标题搜索。

## 验收标准
- [ ] 同一份样本在双端可以播放音频和打开引用的确切舞台版本。缺失、不可用或无权访问时局部提示，不影响其余内容，不预加载音频或全部舞台。
- [ ] 教师能区分降级草稿、审校意见和生成失败。仅主动修复才发起修订，失败保留原版。接受修订后跨端重开状态一致，过期版本不确认，人工确认不等于自动核验。
- [ ] 搜索可命中未加载页，类型、分页和用户隔离有效，旧响应不覆盖新结果；未传 q 行为不变。长按复制 AI 回复保留公式原文及换行。
- [ ] LiveTalk 结构化预览兼容旧文本，五档语速有生效反馈，失败不误报、不打断通话。
- [ ] 成人可随时对照原题；仅可复核的互动内容允许预览，明确批准后才能授课。摘要失效需重新复核，不混用静态片段批准，Ward 自学不变。
- [ ] 成人主动点选后可追问或定向修订。错误来源、非法字段、超长消息和过期选区无效，无有效锚点不发整份修订。退出恢复拖拽及原有追问。

## 实现计划（Gate 1 已确认）
1. 第一批（1–5）：先在 `contracts/render/contract.json` 及双端契约测试加入代表样本，核实实际音频来源与授权；更新 App `core/api/models/artifact_block.dart`、`shared/renderers/block_registry.dart`、`features/education_document.dart`，通过页面回调加载、播放、分享或打开指定版本。复用现有播放器和路由，处理互斥与释放。`guardian_courseware_page.dart`、`core/api_client.dart` 接入审校提示、主动修复与带状态版本的 accept。
2. 第二批（6–8）：`duxue-server/app/api/v1/artifacts.py` 及列表查询按权限、类型、字面标题子串过滤后分页。App `library_page.dart` 防抖、重置游标、丢弃迟到响应；`guardian_question_page.dart` 提供复制。`core/live_talk.dart`、`live_talk_page.dart`、`live_talk_room.dart` 对齐[对谈契约](../../docs/technical/topic-live-talk.md)，核对 Android `LiveTalkBridge.kt` 和 iOS `LiveTalkPlugin.swift` 所用 SDK 的调速能力，不支持时明确标注限制，不假装已生效。
3. 第二批（9–10）：`core/api/models/artifact_delivery.dart` 与 `features/artifact/delivery_page.dart` 区分学生自学、教师预览和学生展示，使用服务端返回的 stage.id，切换时清理批准状态。复用原题数据。`shared/renderers/math_stage_host.dart` 沿用可信外层，下发 picker、校验 selected；`interactive_stage.dart` 和成人对话层绑定资源、版本与锚点，不改沙箱结构。
4. 每项配入口及异常测试。扩展 Flutter `artifact_contract_test.dart`、`artifact_delivery_test.dart`、`artifact_review_regression_test.dart` 和对应功能测试；服务端 pytest 覆盖跨页、特殊字符、权限和旧接口兼容；Web 按 `.nvmrc` 跑 npm test 及受影响构建。按 `.flutter-version` 跑 flutter analyze、flutter test 和原生双端构建，记录真实结果。对照同一资源跨端重开；检查默认路径无新增推理、整库加载或后台舞台。

## 实现清单（完成度，做完一项把 [ ] 改成 [x]）
- [x] 1. 音频播放、保存、分享
- [x] 2. stage_ref 指定版本跳转、返回与失效提示
- [x] 3. 草稿与降级提示、按审校意见修复
- [x] 4. 接受修订与跨端状态同步
- [x] 5. 共享渲染契约及关键行为回归
- [x] 6. 资源库全量标题搜索
- [x] 7. AI 回复复制
- [x] 8. LiveTalk 结构化方案及语速
- [x] 9. 原题卡、全屏对照、整份互动复核批准与静态切换
- [x] 10. MathStage 点选提问与定向修订

## 验证记录（2026-12-22，待实机与跨端验收）
Flutter 3.47.7 全量 269 项、analyze、Android debug APK 通过。服务端定向 38 项通过；Web 单测 38 项、生产构建、Chromium 浏览器回归通过，默认 Chrome 全屏检查超时。iOS 仅通过 Swift 语法检查，缺完整 Xcode 和 CocoaPods。未使用付费通话。

真机复测追加：小米 13 原生桥接 2 项通过。历史乘法竖式 v2 暴露静态投影与点选问题，按后续修复要求将服务端范围扩至交付查询和舞台点选桥接。实测教师复核、整份批准、学生授课与下一步、标题点选反馈、搜索空态、复制与会前调速通过。最终 Flutter 272 项、analyze、Android debug 构建及服务端专项 33 项通过。服务端全量单测 1575 通过、24 失败，失败用例分组隔离后通过；答疑配置替身缺少 `tutoring_assessment_mode` 的导入顺序问题未解决。

- [ ] 同账号实测音频保存分享、舞台引用与接受修订跨端重开。
- [ ] 双端真机检查 WebView 点选、授课复核与失效，运行原生桥接测试。
- [ ] 补 iOS 构建和 LiveTalk 真机调速，SDK 提交成功不等于听感已验证。复测默认 Chrome 全屏。

## 备注
独立真机验收沿用 [LiveTalk 清单](live-talk.md)，记录 Android/iOS 实际语速、音质、打断、设备切换、弱网、后台恢复及挂断清理，不以模拟测试代替。录音、无线投屏、连讲、离线库与视觉 Diff 不在本轮范围。若现有接口不足需扩大范围，先列出证据再确认。
