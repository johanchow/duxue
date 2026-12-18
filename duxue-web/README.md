# 读学工作台（教师与家长端）

使用 Node 22.21.1 与 npm。先按 [Server README](../duxue-server/README.md) 启动 FastAPI，再在本目录运行：

```sh
nvm use
npm ci
npm run dev
```

本地入口为 http://127.0.0.1:3031 。默认上游为 http://127.0.0.1:8000 ，可通过 `DUXUE_API_URL` 指定。邮箱和短信验证码、Agent 配置、推理和文件存储使用上游服务的配置。

发码前的人机验证使用[双端 CAPTCHA 配置](../docs/deployment.md#guardian-双端发码人机验证)。

## 验证与运行

```sh
npm test
npm run build
node --test tests/session-restart.mjs
```

在另一个终端运行 `npm start`，然后安装浏览器回归的 Python 依赖并执行测试。CI 使用 Python 3.12。

```sh
browser_test_venv="$(mktemp -d)"
python3 -m venv "$browser_test_venv"
"$browser_test_venv/bin/python3" -m pip install -r tests/requirements.txt
MATHSTAGE_PYTHON="$browser_test_venv/bin/python3" npm run test:browser
```

浏览器回归默认使用本机 Chrome 与已启动的 Web 服务。可以通过 `WEB_TEST_URL` 和 `CHROME_CHANNEL` 选择目标。测试通过 Python 调用服务端实际的 HTML 装配函数，验证 CSP、Bridge、步骤交互、消息来源隔离、异常/启动超时/心跳中断降级与授课恢复，并用 PyMuPDF 检查学生版打印内容。API 响应使用固定数据。服务端契约测试见 [教学产物测试](../duxue-server/tests/contract/api/test_education_documents.py)。

认证回归覆盖安全验证脚本加载失败与重试、失效实例回调、通过验证后才请求发码、服务端拒绝后重新验证、发码冷却，以及登录注册切换时保留账号和验证码。测试使用 SDK 与 API 替身，不发送真实短信或邮件。

正式入口与发布流程见 [Guardian Web 正式部署](../docs/deployment.md#guardian-web-正式部署)。生产部署运行一个 Next.js Node 实例，经 HTTPS 反向代理，保留 Host，配置 `GUARDIAN_WEB_ORIGIN` 为浏览器访问的完整源。反向代理需支持长请求、流式响应和最多 10 MiB 的图片请求体。浏览器只持有 HttpOnly 会话标识。单个 Node 实例持有服务端令牌并串行续期，会话有效期一天。通过回环地址直接访问时，会话文件保存在 Web 项目的 `.local/guardian-web-sessions/`，同一入口重启后可恢复。其他部署可配置 `DUXUE_WEB_SESSION_DIR` 指向单实例专用的持久目录，默认使用内存。账号、工作对话和已保存资源持久化在 FastAPI 的业务库。扩至多个 Web 实例前需要共享会话存储。

若入口有反向代理，由它覆盖 `X-Real-IP`，将 `GUARDIAN_TRUSTED_EDGE_IP` 配置为该代理的实际连接地址。FastAPI/Uvicorn 的受信代理列表仅包含 Web 服务所在地址，以按真实客户端执行验证码来源限流。

## 教学流程

工作台采用单一通用输入框，直接描述教学需求或上传材料即可由 Agent 自主规划并生成教学资源；空对话时提供高频上手示例，进入对话后自动收起。查看批改页时可对照原卷，从一道错题继续创建练习或讲解课件。备课输出支持修订、撤销重做与选择是否打印参考答案。资源库按类型查找已保存资源，支持重开、重命名和删除。

互动课件由服务端核验基线、HTML 沙箱预运行及独立教学审核后交付，Web 使用隔离 iframe 展示。启动超时、心跳中断或脚本异常时显示容器外的静态降级内容，可以重新加载。运行与审核边界见 [MathStage 设计](../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime)。

核心真实服务验证通过 `npm run test:courseware:live` 手动执行，覆盖生成交互、局部修订/撤销重做、保存重开，不接入 PR 或发布前 E2E。账号准备、环境要求、feature map 与证据格式见[手动验收](tests/README.md)。

## 首页演示视频

首页视频使用运行时环境变量 `HOME_DEMO_VIDEO_URL`，填同源视频路径或 HTTPS MP4 地址。未设置时隐藏视频区与导航入口，保留学生问答、教师课件与家长晚报。配置后提供原生播放控件，支持移动端内联播放。Docker 部署时在 Compose 环境文件中设置该变量。

## 官网样例

- 学生区的「3D 四季实验」来自学生端「3D 四季实验 · 定轴变光探因」第 2 版。经静态安全检查，用 [render_stage](../duxue-server/app/presentation/artifact/__init__.py) 以 `guardian_view=False` 离线装配为 `public/examples/seasons.txt`，`seasons.webp` 为同版首屏回退图。访客点击后由 [LessonPreview](src/features/landing/LessonPreview.tsx) 加载至隔离的 MathStageHost。替换样例时复测两分两至的半球季节和零倾角读数。旁边的三轮问答独立取自评测用例 `adaptive-seasons-transfer` 的通过记录，保留原文与轮次，不携带用户、会话或请求标识。首页山景仅用于品牌展示，渲染与回退见[前端设计](../docs/technical/ARCHITECTURE-frontend.md#液态玻璃与降级)。
- 教师区展示 2025 年高考全国一卷数学第 17 题测试课件。预览图截自第 10 步。独立的 `public/examples/pyramid.txt` 由服务端 [assemble_sandbox_html](../duxue-server/app/infrastructure/media/html_sandbox.py) 从课件版本的 HTML 与 three、katex 依赖离线装配，使用 guardian_view。更换样例时先检查正文及脚本，运行 check_html_static_safety，不导出版本对象、账号、照片或附件地址。导出仅对模型区补充 `touch-action: pan-y pinch-zoom`，保留原脚本和推导。保持纯文本分发，由 [MathStageHost](src/renderers/MathStageHost.tsx) 在隔离环境中运行。首页不连接测试库，也不重新生成课件。
- 家长区来自 Flutter 晚报组件的测试数据截图。样例展示学习记录与证据缺失提示，不关联其他展区的对话。
