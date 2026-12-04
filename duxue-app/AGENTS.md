# Flutter 开发入口

分层与契约归[统一前端设计](../docs/technical/ARCHITECTURE-frontend.md)，角色和平台细节归[App 设计](../docs/technical/design-app.md)。

请求及反序列化放在 lib/core/api，跨页面状态使用 Riverpod，特性变更放在 features 对应 controller。shared/renderers 接受模型和回调，禁止依赖 API client、provider 和页面。页面只组合状态与视图。

使用 .flutter-version 指定的 SDK。行为变更配套入口测试，运行 flutter analyze 和 flutter test；原生插件还须检查目标平台构建及实际桥接。
