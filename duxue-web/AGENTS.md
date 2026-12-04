<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## 工作台实现

按[统一前端设计](../docs/technical/ARCHITECTURE-frontend.md)组织新增代码。传输及类型归 src/api，特性变更归 features 下的 hooks，renderers 只接收数据和回调，页面组合状态与组件。渲染器禁止请求数据或依赖 store。

使用 .nvmrc 指定的 Node 和 npm。行为变更配入口测试，运行 npm test 和 npm run build；涉及工作台交互时运行浏览器回归。
