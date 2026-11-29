# 读学工作台（教师与家长端）

使用 Node 22.21.1 与 npm。先按 [Server README](../duxue-server/README.md) 启动 FastAPI，再在本目录运行：

```sh
nvm use
npm ci
npm run dev
```

本地入口为 http://127.0.0.1:3031 。默认上游为 http://127.0.0.1:8000 ，可通过 `DUXUE_API_URL` 指定。邮箱和短信验证码、Agent 配置、推理和文件存储使用上游服务的配置。

## 验证与运行

```sh
npm test
npm run build
npm run test:browser
npm start
```

浏览器回归使用本机 Chrome 与已启动的 Web 服务。可以通过 `WEB_TEST_URL` 和 `CHROME_CHANNEL` 选择目标。浏览器回归固定接口响应以覆盖不兼容的课件、授课恢复、公式与打印。服务端契约测试见 [教学产物测试](../duxue-server/tests/contract/api/test_education_documents.py)。

生产部署运行一个 Next.js Node 实例，经 HTTPS 反向代理，保留 Host，配置 `GUARDIAN_WEB_ORIGIN` 为浏览器访问的完整源。反向代理需支持长请求、流式响应和最多 10 MiB 的图片请求体。浏览器只持有 HttpOnly 会话标识。单个 Node 实例在内存中持有服务端令牌并串行续期；会话有效期一天，进程重启后重新登录。账号、工作对话和已保存资源持久化在 FastAPI 的业务库。扩至多个 Web 实例前需要共享会话存储。

若入口有反向代理，由它覆盖 `X-Real-IP`，将 `GUARDIAN_TRUSTED_EDGE_IP` 配置为该代理的实际连接地址。FastAPI/Uvicorn 的受信代理列表仅包含 Web 服务所在地址，以按真实客户端执行验证码来源限流。

## 教学流程

工作台采用单一通用输入框，直接描述教学需求或上传材料即可由 Agent 自主规划并生成教学资源；空对话时提供高频上手示例，进入对话后自动收起。查看批改页时可对照原卷，从一道错题继续创建练习或讲解课件。备课输出支持修订、撤销重做与选择是否打印参考答案。资源库按类型查找已保存资源，支持重开、重命名和删除。

课件采用服务端核验的版本。支持的结构化预置图元由受信代码绘制，SVG 以图片载入；未知版本、图元和生成脚本使用审核后的图文。当前生产者对生成 JS 执行静态降级。对应的启用门禁见 [MathStage 设计](../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime)。
