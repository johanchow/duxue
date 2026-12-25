# 读学系统 — 国际化（多区域部署 · 多模型网关 · 多语言）架构专题设计

> 状态：架构规划设计（v1.3 · 2026-12-13）  
> 归属域：全系统跨端基础设施、AI 网关、Admin 配置与本地化（`Server` / `Admin` / `Web` / `App` / `Gateway`）  
> 关联：[全系统技术架构](ARCHITECTURE.md) · [服务端详细设计](design-server.md) · [Agent 与 Workflow 配置](design-agent.md) · [管理台设计](design-admin.md) · [App 端技术设计](design-app.md)

> [!IMPORTANT]
> **【必读 · 四个顶层架构原则】**
> 1. **区域与语言解耦**：国际化不是“CN = 中文、US = 英文”，而是**区域部署与语言能力正交**——区域决定数据在哪里、用什么基础设施与供应商，语言决定界面与内容如何表达，课程体系决定如何教学。
> 2. **控制面与数据面解耦**：统一配置管理（单一 Admin），区域独立执行（CN 阿里云 ECS / US AWS EC2），业务数据默认不跨区。
> 3. **模型能力与供应商解耦**：任务声明需要什么能力（Model Profile），区域策略决定由哪个供应商与模型提供。
> 4. **配置定义与运行实例解耦**：一份逻辑配置（Workflow / Prompt / Schema），按目标区域编译为可验证、可追踪、可回滚的运行快照。
>
> **【已定关键落地决策】**
> - **App 分区域打包**：`duxue-app` 采用国内 CN APK vs 国际版 AAB/IPA 分区域打包，延续编译期 `--dart-define` 注入各区 API 与验证域名，不引入运行期跨区选服复杂度。
> - **Admin 指针二维定位**：保留 `environment=test|prod` 隔离与生产安全校验，发布指针按 **`(environment, region)`** 两维定位（禁止用 `prod-cn` / `prod-us` 替换 `prod`）。
> - **海外 Cell**：部署在 **AWS 美国西部（`us-west-2`，俄勒冈）**，区域码 **`us`**。Bedrock 跨区推理配置使用 `us.*`；未配置用户时区时兜底 `America/Los_Angeles`。

---

## 一、双区域部署与基础设施架构（Cell / Stamp 拓扑）

### 1.1 总体拓扑：双区独立业务 Cell + 单一 Admin 控制面

```mermaid
flowchart TB
    subgraph ADMIN["单一 Admin 控制面（内部研发/教研）"]
        AD["duxue-admin<br/>1 份 Workflow/Prompt Bundle<br/>含 cn/us Model Profiles"]
        P_CN["发布指针: (env=prod, region=cn) -> R18"]
        P_US["发布指针: (env=prod, region=us) -> R18"]
        AD --> P_CN
        AD --> P_US
    end

    subgraph CN["国内单元 Cell: cn (阿里云 ECS)"]
        CN_APP["App (CN APK) / Web (CN) / Gateway"]
        CN_SRV["duxue-server (DEPLOY_REGION=cn)<br/>FastAPI · Celery · Math/HTML Sandbox"]
        CN_DATA["PostgreSQL + Redis + 阿里云 OSS"]
        CN_AI["AI: DashScope + 阿里云 IQS / NLS / PNVS / Captcha"]
        CN_APP --> CN_SRV
        CN_SRV --> CN_DATA
        CN_SRV --> CN_AI
    end

    subgraph US["海外单元 Cell: us (AWS 美国西部 us-west-2 EC2)"]
        US_APP["App (Global AAB/IPA) / Web (US) / Gateway"]
        US_SRV["duxue-server (DEPLOY_REGION=us)<br/>FastAPI · Celery · Math/HTML Sandbox"]
        US_DATA["PostgreSQL + Redis + AWS S3"]
        US_AI["AI: AWS Bedrock (生产主选) + OpenRouter (评测/特定模型补充)<br/>+ Tavily/SES/Turnstile/海外语音"]
        US_APP --> US_SRV
        US_SRV --> US_DATA
        US_SRV --> US_AI
    end

    P_CN -.->|"30s 轮询 + 本地 last-good.json 容错"| CN_SRV
    P_US -.->|"30s 轮询 + 本地 last-good.json 容错"| US_SRV
```

### 1.2 对象存储抽象（补齐 `S3Storage`，客户端零改动）
- **现状优势**：`duxue-app`（`api_client.dart`）、`duxue-web`（Next.js BFF 代理）、`duxue-gateway`（`cloud.go`）上传全部走服务端签发的预签名 URL + `PUT` 直传，**三端均无 OSS SDK 依赖**。
- **服务端改造**：
  - `duxue-server/app/bootstrap/settings.py`：`STORAGE_BACKEND` 枚举从 `{"local", "oss"}` 扩展为 `{"local", "oss", "s3"}`，补充 `S3_REGION`、`S3_BUCKET`、`S3_CAMERA_BUCKET`、`S3_ENDPOINT_URL`（可选）及标准 AWS IAM Role / AK 凭据支持。
  - `duxue-server/app/infrastructure/storage/object_storage.py`：新增 `S3Storage`（基于 `boto3`），实现与 `OssStorage` 一致的 `upload_url() -> (url, expires, headers)`、`get_bytes()`、`delete()` 接口；将阿里云专有头 `x-oss-forbid-overwrite: true` 适配为 S3 条件写 `If-None-Match: *`（或按策略签入 presigned headers）。
  - 静态分发脚本（`scripts/publish-download.py`、`scripts/publish-website.py`）：海外发布按需增加 S3 + CloudFront 目标（App 国际版主渠道走 Google Play / App Store，不再强依赖下载页）。

### 1.3 认证、通信与风控解耦
当前认证体系在 `+86` 手机号与阿里云验证码 2.0 上存在强耦合，改造策略如下：

| 能力 | 国内（`cn`） | 海外（`us`） | 架构改造点 |
| :--- | :--- | :--- | :--- |
| **登录主方式** | 手机号短信 + 邮箱验证码 | **邮箱验证码优先**（后续可扩展 Google / Apple Sign-In） | 现有 `infrastructure/messaging/email.py` 已是标准 SMTP，直接对接 **AWS SES** 即可 |
| **手机号短信** | `+86` + 阿里云 PNVS（`pnvs.py`） | 可选：E.164 国际号码 + AWS SNS / Twilio | `api/contact.py` 与 `login_page.dart` 移除 `+86` 11 位硬编码正则；按 `SMS_PROVIDER=pnvs\|sns\|disabled` 抽象 |
| **人机验证（Captcha）** | 阿里云验证码 2.0（`region: 'cn'`） | **Cloudflare Turnstile** | 服务端抽象 `CaptchaVerifier`；Web `CaptchaButton.tsx` 按环境变量渲染对应组件并更新 `next.config.ts` CSP；App `auth_captcha.dart` 继续复用 WebView 壳加载对应区域的 `/auth-captcha` |

### 1.4 CI/CD 与构建配置解耦
- **GitHub Actions**：将 `server-deploy.yml`、`guardian-web-deploy.yml` 拆分为 `production-cn` 与 `production-us` 两个 GitHub Environment（或矩阵发布），统一复用 `ghcr.io` 镜像（现有 Dockerfile 均为官方基础镜像，AWS EC2 拉取无障碍）。
- **消除硬编码**：
  - `duxue-web/deploy/docker-compose.yml` 与 `deploy.sh` 移除硬编码域名 `create.duxuelai.xyz` 与国内 Captcha 常量，改为 `.env` 注入；
  - `duxue-server/app/bootstrap/settings.py` 泛化对库名 `duxue-prod` 的硬校验（改由显式 `APP_ENV=production` 与环境标识保护）；
  - `duxue-app` 在 `app-release.yml` / `codemagic.yaml` 中维护两套构建 Profile：`cn`（注入国内 `API_BASE_URL` / `GUARDIAN_CAPTCHA_URL` 产出 APK）与 `global`（注入美国区域名产出 AAB / IPA）。

---

## 二、多模型网关与非 LLM 生态解耦

### 2.1 LLM / VLM 多 Provider 网关架构
当前 `app/infrastructure/ai/` 存在 4 处 DashScope 强耦合：
1. `client.py` 只有全局唯一 `dashscope_client()`，`settings.py` 强校验 `VLM_API_KEY` 非空；
2. `components.py`、`inference.py` 无条件发送 DashScope 专有字段 `extra_body={"enable_thinking": ..., "thinking_budget": ...}`；
3. `thinking_policy.py`、`intent_classifier.py` 按 `qwen` / `deepseek` 模型名前缀硬编码能力探测；
4. `components.py` JSON 修复兜底硬编码 `"qwen3.8-flash"`。

**目标架构**：
- **凭据池与客户端工厂（`settings.py` + `client.py`）**：
  - 支持同时配置多组 Provider 凭据（`DASHSCOPE_*`、`AWS Bedrock`（优先 IAM Role 免密）、`OPENROUTER_*`、以及可选的原生 `GEMINI_*` / `OPENAI_*`）；启动校验改为「至少配置一个当前区域所需 Provider 即可」。
  - `model_client(provider, timeout)` 按 Provider 构造并缓存客户端（`dashscope` / `openrouter` 走 `openai.OpenAI`，为 `openrouter` 自动注入可选 `HTTP-Referer` 与 `X-Title` headers；`bedrock` 复用 `boto3` 的 `bedrock-runtime` 客户端，零新增重型依赖）。
- **协议适配器（`ProviderAdapter`）**：
  将 `thinking_policy.py` 与请求组装抽离为按 Provider 实现的参数翻译器：

| 统一内部契约 | `dashscope` 适配 | `bedrock` 适配（海外生产主选） | `openrouter` 适配（评测 / 特定模型补充） |
| :--- | :--- | :--- | :--- |
| **调用协议** | OpenAI SDK 兼容接口 | `boto3 bedrock-runtime` `converse` / `converse_stream`（IAM Role 鉴权） | OpenAI SDK 兼容接口 |
| `thinking_effort: "off"` | `extra_body={"enable_thinking": False}` | 不传推理配置（或关闭模型思考参数） | 不传 `enable_thinking`；按需传 `extra_body={"reasoning": {"effort": "none"}}` 或省略 |
| `thinking_effort: "low"\|"medium"\|"high"` | `extra_body={"enable_thinking": True, "reasoning_effort": ..., "thinking_budget": ...}` + 强制流式 | 通过 `additionalModelRequestFields` 映射各模型族推理预算（如 Claude `thinking: {type: "enabled", budget_tokens}`） | `extra_body={"reasoning": {"effort": ..., "exclude": False}}` |
| 思考流字段读取 | `delta.reasoning_content` | 解析 `contentBlockDelta.delta.reasoningContent` | 兼容读取 `delta.reasoning` / `delta.reasoning_content` |
| 视觉能力判断 | 读取模型元数据 `accepts_images`（移除 `_VISION_INTENT_PREFIXES` 前缀猜测） | 同左，不再靠前缀判断 | 同左，不再靠前缀判断 |
| JSON 语法修复兜底 | 走当前区域配置的 `repair_fast` 模型槽位，移除 `"qwen3.8-flash"` 硬编码 | 同左 | 同左 |

### 2.2 国际模型选型策略（AWS Bedrock 生产主选 + OpenRouter 评测与补充）
既然海外业务单元部署在 **AWS 美国西部（`us-west-2`）**，国际区采用 **「AWS Bedrock 为生产主选，OpenRouter 用于离线模型对比评测、主备容灾与特定模型补充」** 的分层策略：

- **为什么 AWS Bedrock 作为海外生产主选**：
  1. **K-12 数据隐私与合规**：Bedrock 承诺业务数据不用于模型训练，支持 VPC PrivateLink 内网直连与 AWS 统一 DPA，面对美国儿童在线隐私（COPPA）与州隐私法（如 CCPA/CPRA）审查远优于第三方中转网关；
  2. **同区低延迟与高可用 SLA**：美国西部 EC2 经 AWS 骨干网直连，免去 OpenRouter 二次转发的额外跳数与双层限流，且可复用 EC2 IAM Role 免密鉴权；
  3. **原生补齐 Batch VLM 短板**：`inference.py` 摄像头离线批处理需要 Batch API，OpenRouter 不支持，而 **Bedrock 原生支持基于 S3 的 Batch Inference**，与海外 S3 存储天然闭环；
  4. **账单与运维统一**：EC2 / RDS / S3 / SES / Bedrock 统一归口 AWS，复用 `boto3` 依赖。
- **为什么仍保留 OpenRouter（评测对比 + 特定模型补充）**：
  1. **模型目录边界**：Bedrock 主力覆盖 **Anthropic Claude、Amazon Nova、DeepSeek、Meta Llama、Mistral** 等，**不包含 Google Gemini 与 OpenAI GPT**。若视觉快路径或长课件实测 Gemini / GPT 性价比更优，可通过 OpenRouter（或原生 API）精准补充；
  2. **离线横评与容灾**：`evals/` 离线评测用一套 OpenRouter Key 即可横向对比全球各家模型效果，线上也可作为非敏感/兜底槽位的跨供应商容灾备份。
- **美国西部落地实操注意**：`us-west-2` 调用最新 Claude 等模型时，建议通过 Bedrock **Cross-Region Inference Profile（`us.*`）** 提升配额上限与可用性。

### 2.3 非 LLM 阿里云强耦合能力解耦清单
App 端语音与上传均经服务端代理，因此在服务端抽象以下 4 类 Provider 后，**App 端无需任何协议改动**：

| 能力 | 当前强耦合位置 | 隐患 | 国际区替代选型与抽象接口 |
| :--- | :--- | :--- | :--- |
| **生图 / 语义改图** | `application/tools/atomic/image_tools.py` | 未配 `IMAGE_GENERATION_API_URL` 时自动拿 `VLM_API_BASE_URL` 拼 DashScope 原生路径，切 OpenRouter 会拼出非法 URL | 显式 `IMAGE_PROVIDER=dashscope\|openai\|gemini`，海外接 OpenAI `gpt-image-1` 或 Gemini Imagen |
| **联网搜索（文本+搜图）** | `infrastructure/ai/learning_search.py` | 硬编码阿里云 IQS（`cloud-iqs.aliyuncs.com`） | 抽象 `SearchProvider`（`iqs` / `tavily` / `brave` / `disabled`） |
| **实时 ASR** | `infrastructure/ai/asr.py` | 绑定 DashScope WSS 双工 / Realtime 协议 | 抽象 `AsrProvider`（`dashscope` / `deepgram` / `openai_realtime`），保持 `/ws/asr/transcribe` 输出契约不变 |
| **流式朗读 & 点读 TTS** | `speech_task.py`、`aliyun_tts.py` | 1) 数学公式硬编码切 `cosyvoice-v3-flash`（`longanyang`）；2) `aliyun_tts.py` 走阿里云 NLS 且**直接复用 `OSS_ACCESS_KEY`**，海外去 OSS 会报错 | 抽象 `TtsProvider`（`dashscope_nls` / `openai_tts` / `azure_speech` / `elevenlabs`），保持 `audio/mpeg` 响应契约不变 |

---

## 三、Admin 配置维护架构（单一 Workflow 事实源）

为避免 CN 和 US 演化出两套相互漂移的 Workflow JSON 与 Prompt，Admin 必须坚持 **“1 套 Admin + 1 份统一 Release Bundle + 包内区域模型路由 + 多区发布指针”**。

### 3.1 Bundle 内解耦：逻辑模型槽位（Model Profiles）
读学各 Agent / Gate 的任务特性与 SLA 约束差异很大（如：意图分类追求极低延迟、题干识别侧重视觉精度、高考综合题求解需要深度长链推理、防泄题 Judge 关注结构化判定稳定性、互动课件生成需要 24K 超长 HTML 输出稳定性、视觉行为分析关注低成本多图识别、结构化 JSON 修复侧重确定性纠错）。**因此保留 Model Profile 抽象，但不预先限定槽位数量**——按任务能力特征与 SLA 边界按需定义，避免为了强行收敛而迫使异构任务共用不匹配的模型栈。

1. **Bundle 内新增 `routing/model-profiles.json`**：
   按区域定义每个能力槽位对应的 Provider 与主备模型栈（数组顺序即 fallback 顺序，以下仅为示意）：
   ```json
   {
     "profiles": {
       "math_reasoning_pro": {
         "cn": [
           { "provider": "dashscope", "name": "qwen4-max", "thinking_effort": "medium", "timeout_ms": 120000 }
         ],
         "us": [
           { "provider": "bedrock", "name": "us.anthropic.claude-sonnet-4-20250514-v1:0", "thinking_effort": "medium", "timeout_ms": 120000 },
           { "provider": "openrouter", "name": "google/gemini-2.5-pro", "thinking_effort": "medium", "timeout_ms": 120000 }
         ]
       },
       "courseware_long_html": {
         "cn": [
           { "provider": "dashscope", "name": "qwen4-max", "thinking_effort": "medium", "timeout_ms": 150000 }
         ],
         "us": [
           { "provider": "bedrock", "name": "us.anthropic.claude-sonnet-4-20250514-v1:0", "thinking_effort": "medium", "timeout_ms": 150000 }
         ]
       },
       "structured_judge_fast": {
         "cn": [
           { "provider": "dashscope", "name": "qwen3.8-flash", "thinking_effort": "off", "timeout_ms": 30000 }
         ],
         "us": [
           { "provider": "bedrock", "name": "us.amazon.nova-pro-v1:0", "thinking_effort": "off", "timeout_ms": 30000 },
           { "provider": "openrouter", "name": "google/gemini-2.5-flash", "thinking_effort": "off", "timeout_ms": 30000 }
         ]
       }
     }
   }
   ```
2. **Agent / Gate JSON 引用槽位 + 可选局部覆盖**：
   - `ModelDefinition`（`app/agent_specs/definitions.py`）扩展支持 `profile: str | None`、`provider: str | None` 及按区局部覆写 `region_overrides: dict[str, ModelOverride]`。
   - 常规组件声明 `profile`（共享 `temperature` / `max_output_tokens`）；少数对某模型参数高度敏感的组件可通过 `region_overrides` 做最小化局部微调。
3. **运行时按 `DEPLOY_REGION` 展开，零破坏兼容性指纹**：
   - `release_runtime.py` 传入 `region=settings.deploy_region`（`cn` / `us`），`compile_bundle(bundle, region=...)` 在编译期将 `profile` 展开为当前区域的真实 `models[]`。
   - `admin_bundle.py` 的 `_frozen()` 本已排除 `models` 内的运行参数（`name`/`timeout_ms`/`thinking_effort` 等）；将 `routing/model-profiles.json` 同样归为非冻结运行值，修改模型映射**不会破坏 `compatibility` 指纹**。
   - **向后兼容**：旧版内联 `models[]`（无 `profile` / `provider` 字段）默认回退 `provider="dashscope"`，确保现有国内线上快照无缝兼容。

### 3.2 单 Admin + 二维发布指针 `(environment, region)` 与生产保护

> [!CAUTION]
> **禁止用 `prod-cn` / `prod-us` 直接替换 `environment="prod"`**。  
> 原因：运行端 `release_runtime.py`（L33–38）既对 `release.environment` 做精确匹配，又**仅在 `expected_environment == "prod"` 时强制执行生产图片审核配置校验（`image_review.require_configuration`）**；且 Admin 测试库（`duxue-admin-test`）与生产库（`duxue-admin-prod`）按 `environment` 物理隔离。只改发布端会导致旧实例拒载；两端都直接改名又极易静默跳过生产安全校验。

- **二维定位模型**：
  - 保留 `environment` 闭集为 `test | prod`（继续承担测试/生产库隔离及一切生产级强校验门禁）；
  - 在 `agent_environments` 指针表与 `/release`、`/ack` 协议中新增独立维度 **`region`（`cn | us`）**，联合主键/唯一约束为 `(environment, region)`；
  - 同一份不可变快照 `R<N>`（存于 `agent_releases`）可分别被 `(prod, cn)` 与 `(prod, us)` 指针指向，实现先发 `(prod, us)` 灰度验证、再将同一个 `R<N>` 推广至 `(prod, cn)` 或按区独立回滚。
- **旧 `prod` 指针平滑迁移顺序（防停机、防跳检）**：
  1. **Step 1（Admin 向后兼容升级）**：数据库迁移给 `agent_environments` 增 `region` 列，将现有唯一 `prod` 指针回填为 `(environment="prod", region="cn")`；`/release` 接口在请求未带 `region` 查询参数时默认回退解析 `region="cn"`，且响应中仍保留 `environment: "prod"`。**此时存量国内 Server 零感知、继续正常拉取并执行 `prod` 校验**；
  2. **Step 2（Server 升级）**：`ReleaseRuntime` 新增 `expected_region` 校验，拉取 `/release?region={DEPLOY_REGION}`，同时保留 `expected_environment == "prod"` 生产保护门禁不变；
  3. **Step 3（开通海外指针）**：在 Admin 生产库初始化 `(environment="prod", region="us")` 指针并指向经 US 预检通过的 Release；
  4. **Step 4（调试与容错）**：Admin 调试抽屉增加 `region` 切换（`cn` / `us`）；业务端延续 `last-good.json` 本地原子缓存抵御跨国网络抖动。
- **评测同步**：`evals/live.py` 与 Langfuse Judge 配置支持显式指定 `--region cn|us` 或目标 Provider，避免硬编码 `provider: "duxue-dashscope"`。

---

## 四、多语言与本地化架构（i18n / l10n）

### 4.1 区域与语言正交：6 维本地化上下文模型与优先级
遵循“区域与语言解耦”原则（例如美国华人家庭在 `us` 区使用中文 UI + 美标课标 + 英文课件，或国内国际学校在 `cn` 区使用英文 UI + IB 课标），系统明确区分以下 **6 个正交业务概念**（不必全部建独立数据库列，但必须独立建模并定义覆盖优先级）：

| 业务概念 | 职责边界 | 存储归属 | 默认值与覆盖优先级（高 → 低） |
| :--- | :--- | :--- | :--- |
| **`deployment_region`** | 基础设施、数据驻留、AI/存储/风控供应商选择 | 部署级环境变量（`DEPLOY_REGION=cn\|us`） | 仅由服务端部署决定，不受用户语言影响 |
| **`ui_locale`** | App / Web 界面文案、错误提示、邮件模板语言 | `users.ui_locale`（可空）+ 客户端本地存储 | 1) 用户显式设置 → 2) 请求 `Accept-Language` → 3) 按区域兜底（`cn: zh-CN`, `us: en-US`） |
| **`response_locale`** | 当前轮次 Agent 对话回复语言 | 请求级运行时上下文（不强制落用户表） | 1) 本轮用户显式要求/输入语言 → 2) 会话最近语言 → 3) `ui_locale` |
| **`content_locale`** | 互动课件、作业批改、晚间报告、导出文档等产物语言 | 产物元数据（如 `EduArtifact.meta.content_locale`） | 1) 创建/导出时显式指定 → 2) `response_locale`（报告类取家长 `ui_locale`） |
| **`timezone`** | 业务“今天”、晚间报告截止时间、Sprint 日历计算 | `users.timezone`（及 `observation_settings.timezone`） | 1) 用户/观察显式配置（IANA）→ 2) 客户端上报时区 → 3) 区域兜底（`cn: Asia/Shanghai`, `us: America/Los_Angeles`） |
| **`curriculum`** | 教育体系、学段映射与课标深度（`cn-k12` / `us-ccss` / `ib` / `uk-gcse` 等） | `user_wards.curriculum`（可空） | 1) Ward 显式配置 → 2) 不强行按 `region` 绑定，缺省走通用 K12 策略 |

### 4.2 数据库迁移与彻底清理东八区硬编码
1. **数据库迁移（Alembic）**：
   - `users` 新增 `ui_locale`、`timezone`；`user_wards` 新增可选 `curriculum`；产物元数据记录 `content_locale`。
2. **彻底清理东八区硬编码**：
   - `app/contexts/study/domain/calendar.py`（`WARD_TIME_ZONE = ZoneInfo("Asia/Shanghai")`）改为读取用户/观察配置时区；
   - `app/application/queries/tutoring_evidence.py`（写死 `Asia/Shanghai`）改为与 `evening_reports.py` 一致读取用户时区；
   - `app/workers/celery_tasks.py`（`celery_app.conf.timezone = "Asia/Shanghai"`）切为 `UTC`，所有定时/晚间任务按各用户 `timezone` 计算触发窗口；
   - `duxue-app/lib/features/guardian_report_view.dart` 移除 `UTC+8` 手动偏移，统一使用设备/用户时区。

### 4.3 接口契约与持久化去中文硬编码
- **统一结构化错误码**：服务端所有用户可见错误从裸中文字符串收敛为闭集 `{"code": "...", "params": {...}}`（延续 `guardian_experience.py` 已有范式），由 App / Web 前端按 `ui_locale` 渲染。
- **持久化记录去文案化**：`app/application/commands/evening_reports.py` 不再把中文 `summary` 直接写入 `evening_report_versions.content` JSON，改为存储结构化 `summary_code` 与事实指标，由展示层按 `content_locale` / `ui_locale` 渲染（同步清理旧接口 `evaluation.py` 按中文键 `"学习"` 取值的逻辑）。
- **事务邮件多语言**：`infrastructure/messaging/email.py` 按 `ui_locale` 渲染中/英验证码邮件模板。

### 4.4 Agent Prompt 多语言与 KV Cache 保护
> [!NOTE]
> `app/agent_specs/definitions.py` 强制约束 `system prompt cannot use caller variables`，以保证大模型 KV Prefix Cache 命中率。多语言方案必须遵守该约束。

- **阶段 1（轻量落地，推荐优先）**：
  - System Prompt 保持静态单语骨架（建议逐步收敛为结构清晰的英文系统规则与协议，跨语种指令遵循度更稳）；
  - 全链路透传 `response_locale`（对话）与 `content_locale`（课件/批改/创作产物）至 `user` / context 层，注入明确的输出语言指令；
  - **Judge / Gate 联动**：将 `response_locale` / `content_locale` 一并传给防泄题 Gate 与审稿裁判，避免中文裁判误判英文回答。
- **阶段 2（按需精细本土化）**：
  - 在 `PromptDefinition` 中增加可选的静态 `localized_fragments: dict[str, dict[str, PromptFragmentDefinition]]`，由 `compile_bundle` 预编译为按 `locale` 缓存的静态 System Prompt（依然零运行时变量、满 KV Cache 命中）。
- **拔除中文正则启发式**：
  - 清理 `app/contexts/problem_solving/domain/taxonomy.py` 中的中文关键词正则题型分类（`_OPEN_ACTIVITY_PATTERNS` / `_EXPLICIT_COMPUTE_PATTERNS`），改为纯模型语义分类（同时符合仓库「语义不靠正则」铁律）。

### 4.5 前端三端（App / Web / MathStage）改造要点
- **`duxue-app`（Flutter，现状 46 文件 / ~751 行中文）**：
  - `pubspec.yaml` 引入 `flutter_localizations` 并开启 `generate: true`，新增 `l10n.yaml` 与 `lib/l10n/app_zh.arb`、`app_en.arb`；
  - `MaterialApp.router` 配置 `localizationsDelegates` / `supportedLocales` 与 Riverpod `localeProvider`（持久化用户偏好并同步至服务端）；
  - 替换日期格式化为 `intl` `DateFormat`；`assets/math_stage/index.html` 动态设置 `<html lang>`。
- **`duxue-web`（Next.js Pages Router，现状 19 文件 / ~468 行中文）**：
  - 引入 `next-intl`（或 `next-i18next`）与中英词条 JSON；
  - 修复 `src/Workspace.tsx` 使用中文字符串作 React state 枚举值（`useState('工作台')`）的问题，统一改用英文稳定枚举 key；
  - 替换 `toLocaleDateString('zh-CN')` 为动态 locale，补充 `_document.tsx` 动态 `<html lang>` 与多语言 SEO meta。
- **MathStage 渲染与沙箱**：
  - 6 个核心离线库（`vendor/mathstage-*.js`）本身 0 中文，无需改动；
  - `html_sandbox.py` 与 `scene_spec.py` 移除 `<html lang="zh-CN">` 硬编码，按请求 `locale` 注入；`html_sandbox_executor/Dockerfile` 保留 CJK + Latin 字体支持双语截图。

---

## 五、分阶段落地路线（4 个独立里程碑）

为控制风险、确保国内线上零回归，按以下顺序拆分为 4 个独立迭代（每阶段均可通过自动化测试独立合入主干）：

| 阶段 | 核心交付范围 | 退出验收标准 |
| :--- | :--- | :--- |
| **Phase 1：AI 多 Provider + Admin 路由 + S3 底座** | 1) `ProviderRegistry` + `ProviderAdapter`（DashScope / AWS Bedrock / OpenRouter）；<br>2) Bundle `model-profiles.json` + `DEPLOY_REGION` 解析（兼容旧快照）；<br>3) `duxue-admin` 落地 `(environment, region)` 二维指针、平滑迁移旧 `prod`→`(prod, cn)` 与 Region 调试；<br>4) `S3Storage` 实现与单测 | 现有测试全绿；存量国内实例零感知且 `environment=="prod"` 校验不失效；本地/测试环境跑通 Bedrock / OpenRouter 问答 + S3 预签名上传 |
| **Phase 2：海外基础设施 + AWS 美国西部跑通** | 1) Cloudflare Turnstile 抽象 + AWS SES 邮箱登录；<br>2) 非 LLM Provider 抽象（生图 / 搜索 / ASR / TTS）；<br>3) `production-us` CI/CD 与 Web/Admin 域名去硬编码；<br>4) App `cn` / `global` 双 Profile 构建 | AWS 美国西部（`us-west-2`）EC2 完整拉起 API / Worker / Sandbox / Web，邮箱登录 → 提问 → 课件生成全链路通过 |
| **Phase 3：后端多语言 + 去东八区 + 英文 Prompt 闭环** | 1) DB 新增 `locale` / `timezone` / `curriculum`；<br>2) 拔除 4 处 `Asia/Shanghai` 与 `taxonomy.py` 中文正则；<br>3) 错误码结构化、晚间报告去持久化中文、邮件多语言；<br>4) Prompt 语言透传 + 英文离线评测集回归 | 英文问答、英文作业批改、英文 MathStage 互动课件、非东八区晚间报告均通过端到端验收 |
| **Phase 4：Web & App 前端 UI i18n 收口** | 1) Flutter ARB 提取与语言切换器；<br>2) Next.js i18n 接入与状态枚举去中文化；<br>3) 国际版 AAB / IPA 商店提审准备 | 中/英双语切换零漏翻、零布局溢出，App 国际版与 Web 英文版通过浏览器/真机回归 |
