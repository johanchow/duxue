# 读学系统 — 部署架构与发布规范

> 本文为读学系统中国区（阿里云华南1·深圳）生产部署架构、模块通信、日常运维操作与演进边界的唯一事实源。
> **当前线上状态（2026-12-23）**：已完成三节点拆机切流并对外提供服务；`Deploy CN` 已接入阿里云深圳 ACR 个人版与三机并行拉取，零停服预检（[Run #51245674426](https://github.com/johanchow/duxue/actions/runs/51245674426)）实测 `deploy` 阶段冷拉耗时由 **33 分 22 秒降至 3 分 10 秒**。

---

## 一、部署原则

按[项目约定](../AGENTS.md#铁律不可违反)，测试期只维护当前契约，不为旧版本保留兼容层、双写双读或异常静默降级；发布选在无用户使用的维护窗口，上线后也接受计划内短暂停机。不引入 K8s、同机蓝绿切流、滚动发布或常驻热备 API。

1. **有状态底座全部托管，容器内不自建数据库与缓存**
   - PostgreSQL、Redis、对象存储与镜像加速均使用阿里云托管服务（RDS、云数据库 Redis 7.0 标准主备版、OSS、ACR 个人版），把主备切换、备份与硬件故障隔离交给云厂商。
   - **选型红线**：云 Redis 必须使用支持完整命令集（`BRPOP`、Lua、Pub/Sub）的**标准主备版**，禁止使用命令受限的 Tair Serverless KV。
2. **在线流量与重计算异步任务物理隔离**
   - 在线 HTTP / SSE / WebSocket（ASR）请求（`duxue-api`）与耗时长的异步重任务（`duxue-computer` 上的 Playwright 课件渲染、解题、VLM 观察分析）部署在不同 ECS，避免重任务 CPU/内存尖峰拖慢或 OOM 击穿在线接口。
3. **调度全局单点、控制面保持纯净、任务必须幂等**
   - `celery beat` 全局只运行 **1 个实例**，与 `duxue-admin` 同驻 2C2G 控制面节点 `duxue-schedule`，不在控制面塞入业务 Worker。
   - 数据库并发领取使用 PostgreSQL `FOR UPDATE SKIP LOCKED`；付费 Batch 调用前先落库 `submitting` 并关闭 SDK 自动重试，结果未知时人工按 `ds_name` 对账，禁止盲目重提。
4. **安全沙箱按需 Sidecar，坚持内核级断网隔离**
   - `html-sandbox` 与 `math-engine` 保持 `network_mode: none` + `read_only: true` + `cap_drop: [ALL]`，仅通过同机本地 Unix Domain Socket 通信，不改造成跨机 TCP 服务。
   - `html-sandbox`（`mem_limit: 1536m`）仅用于异步课件预运行，**只在 `duxue-computer` 部署**；`math-engine` 在 API 同步答疑与 Worker 异步解题中均会调用，在两台节点各跑一个无状态 Sidecar。
5. **内网通信与最小公网暴露面**
   - 节点之间、节点到 RDS / Redis / OSS / ACR 拉取全部走**同 VPC 内网地址**（不受 1 Mbps 公网带宽限制且免公网流量费）。
   - `duxue-computer` 不暴露任何公网业务端口；`duxue-admin` 的内部配置接口 `/api/internal/` 仅对 VPC 私网 `:3021` 开放，公网 Nginx 一律返回 404。
6. **生产环境 Fail-Fast，停服后单点迁移**
   - `APP_ENV=production` 下禁止 Redis 不可用回退本地内存、禁止 Celery 入队失败回退 API 本机线程、禁止缺失沙箱 Socket 时启动本机 Chromium。
   - 旧进程停止且队列排空后，由 `duxue-schedule` 单点执行 `alembic upgrade head`（业务库）与 `ops/setup.cjs migrate`（管理库）。

---

## 二、多节点部署架构

### 2.1 三节点生产部署架构图

全部计算与托管资源均位于 **阿里云 华南1（深圳） · VPC `vpc-wz9qrngh6gifk6fugxx3y`**：

```mermaid
flowchart TB
    subgraph Client["公网用户与设备"]
        App["读学 App（Flutter）<br/>/ 教师浏览器"]
        Gateway["家庭采集网关<br/>(duxue-gateway)"]
    end

    subgraph CICD["GitHub Actions 发布链路"]
        GHBuild["Build Server / Admin / Web (CN)<br/>测试通过后发布到深圳 ACR"]
        GHDeploy["Deploy CN（手动维护窗口）<br/>查询深圳 ACR 的 6 个镜像摘要"]
    end

    subgraph VPC["阿里云 华南1（深圳） · VPC vpc-wz9qrngh6gifk6fugxx3y"]
        subgraph ECS1["① duxue-api（2C4G · Ubuntu 24.04 · 47.112.196.243 / 172.27.48.2）"]
            Nginx1["Nginx (:443 HTTPS / WSS / SSE)<br/>维护开关 /var/www/duxue-maintenance/active"]
            Web["duxue-web (Next.js :3031)<br/>命名卷持久化单机 Session"]
            API["duxue-server api (FastAPI :8000)<br/>/health · /readyz · Pool 5+3"]
            Math1["math-engine Sidecar<br/>(network_mode: none)"]
            Nginx1 --> Web & API
            Web -- "专用 Docker 网桥<br/>172.30.31.0/29" --> API
            API -. "本地 Unix Socket (ro)" .-> Math1
        end

        subgraph ECS2["② duxue-computer（2C4G · Ubuntu 24.04 · 47.112.208.176 / 172.27.48.1）"]
            Worker["celery worker (-Q celery -c 1)<br/>课件 / 观察 / 晚报 / 记忆 / 维护 · Pool 2+1"]
            Solver["solving-worker (-Q solving -c 1)<br/>独立异步解题 · Pool 2+1"]
            Sandbox["html-sandbox Sidecar<br/>(Playwright · 1536m · 无网)"]
            Math2["math-engine Sidecar<br/>(无网)"]
            Worker -. "本地 Unix Socket (ro)" .-> Sandbox
            Worker & Solver -. "本地 Unix Socket (ro)" .-> Math2
        end

        subgraph ECS3["③ duxue-schedule（2C2G · Ubuntu 26.04 · 47.107.176.107 / 172.27.54.16）"]
            Nginx3["Nginx (admin.duxuelai.xyz :443)<br/>公网拒绝 /api/internal/"]
            Admin["duxue-admin (Next.js :3021)<br/>+ executor (Python :8011)"]
            Beat["celery beat（全局唯一调度器）"]
            Migrate["migrate（发版单次迁移入口）"]
            Nginx3 --> Admin
        end

        subgraph Managed["阿里云全托管底座（全部走深圳 VPC 内网）"]
            RDS[("阿里云 RDS PostgreSQL<br/>duxue-prod + duxue-admin-prod")]
            Redis[("阿里云 Redis 7.0 标准主备版<br/>DB /0 · 前缀 duxue:prod:")]
            OSS[("阿里云 OSS<br/>业务 + 摄像头 + 下载页 Bucket")]
            ACR[("阿里云深圳 ACR 个人版<br/>命名空间 duxue-server · VPC 拉取")]
        end
    end

    subgraph External["外部云服务 / SaaS"]
        AI["大模型 / ASR / TTS / LiveTalk<br/>(DashScope · Bedrock)"]
        AuthSvc["阿里云人机验证 Captcha 2.0 · 短信 PNVS"]
        Obs["可观测性（Grafana / Loki / Tempo / Langfuse）"]
    end

    App -- "HTTPS / WSS<br/>duxuelai.xyz · create.duxuelai.xyz" --> Nginx1
    Gateway -- "HTTPS" --> Nginx1
    App & Gateway -. "公网预签名 URL 直传/下载" .-> OSS

    GHBuild -- "发布 :commit-sha<br/>(linux/amd64)" --> ACR
    GHDeploy -- "按提交查询镜像摘要" --> ACR
    ACR -. "VPC 内网并行拉取<br/>(@sha256 精确摘要)" .-> ECS1 & ECS2 & ECS3

    API & Worker & Solver & Admin & Migrate -- "VPC 内网 :5432" --> RDS
    API & Worker & Solver & Beat -- "VPC 内网 :6379" --> Redis
    API & Worker & Solver -- "OSS 内网 Endpoint" --> OSS
    API & Worker & Solver -- "VPC 私网 172.27.54.16:3021<br/>Bearer Internal Token (30s 轮询)" --> Admin

    API & Worker & Solver --> AI
    API --> AuthSvc
    API & Worker & Solver & Beat --> Obs
```

### 2.2 基础设施与节点职责清单

#### 托管云资源（免维护）

| 资源 | 规格 / 用途 | 连接与隔离方式 |
|---|---|---|
| **阿里云 RDS PostgreSQL** | 主备高可用版；承载业务库 `duxue-prod` 与管理库 `duxue-admin-prod` | 三台 ECS 全部走 **VPC 内网 `:5432`**；按进程约束连接池（API `5+3`，两个 Worker 各 `2+1`） |
| **阿里云 Redis 7.0** | 云原生标准主备版（1 GB，1 主 1 备）；承载 Celery Broker、课件进度/缓存、未来限流与共享会话 | **VPC 内网 `:6379`**（未开公网）；ECS 安全组授权；专用账号 `duxue_prod` + 逻辑库 `/0` + 键/频道前缀 `duxue:prod:` |
| **阿里云 OSS** | 业务 Bucket、摄像头帧 Bucket（`OSS_BUCKET_CAMERA`）、下载页 Bucket（`duxue-download-page`） | 服务端走深圳内网 `oss-cn-shenzhen-internal.aliyuncs.com`；App/网关走公网预签名 URL 直传 |
| **阿里云深圳 ACR** | 免费**个人版**实例；命名空间 `duxue-server`（自动创建私有仓库）；保存中国区发布镜像 | GitHub Runner 走公网 `crpi-1wd75qgmlpdsj7o1.cn-shenzhen.personal.cr.aliyuncs.com` 推送；三机走 **VPC 内网** `crpi-1wd75qgmlpdsj7o1-vpc.cn-shenzhen.personal.cr.aliyuncs.com` 并行拉取 |

#### 自建 ECS 节点（3 台按职责物理隔离，公网带宽均为 1 Mbps）

| 节点名称 | 规格与系统 | 公网 / 私网 IP | 对外域名 | 运行容器（Docker Compose Profile） | 关键资源与安全配置 |
|---|---|---|---|---|---|
| **`duxue-api`** | 2C4G `ecs.e-c1m2.large`<br/>Ubuntu 24.04 | `47.112.196.243`<br/>`172.27.48.2` | `duxuelai.xyz`<br/>`create.duxuelai.xyz` | `Nginx`、`duxue-web`、`api`（`--profile api`）、`math-engine` | 4G Swap；不部署 `html-sandbox` / Worker / Beat；公网仅开 `80/443`；API 仅绑 `127.0.0.1:8000`，Uvicorn 优雅退出 60s / 容器 75s |
| **`duxue-computer`** | 2C4G `ecs.e-c1m2.large`<br/>Ubuntu 24.04 | `47.112.208.176`<br/>`172.27.48.1` | 无 | `worker` (`-Q celery -c 1`)、`solving-worker` (`-Q solving -c 1`)、`html-sandbox`、`math-engine`（`--profile worker`） | 4G Swap；公网不开业务端口；`html-sandbox` `mem_limit: 1536m`；Worker `prefetch=1`、`stop_grace_period: 390s`、课件软/硬超时 `300s/360s` |
| **`duxue-schedule`** | 2C2G<br/>Ubuntu 26.04 | `47.107.176.107`<br/>`172.27.54.16` | `admin.duxuelai.xyz` | `Nginx`、`duxue-admin`、`executor`、`beat`（`--profile beat`）、发版单次 `migrate`（`--profile tools`） | 纯控制面，严禁塞入业务 Worker；公网 `443` 拒绝 `/api/internal/`；**VPC 私网仅向 `172.27.48.1/2` 放行 `:3021`**；旧单机 `duxue-redis` 已停用 |

*(三台 ECS 统一使用部署用户 `duxue` 与同一份 SSH 密钥，Docker Engine 29.1.3 / Compose 2.40.3；`duxue-api` 需 Compose ≥ 2.33.1 以支持 Web 桥接网络 `gw_priority`。)*

---

### 2.3 模块间通信与交互方式

#### 通信矩阵

| 调用方 | 被调用方 | 协议与地址 | 网络边界 | 认证与隔离机制 | 异常/容错行为 |
|---|---|---|---|---|---|
| **App / Web 浏览器 / 网关** | `duxue-api` Nginx | HTTPS / WSS / SSE（`:443`） | 公网 | TLS（Let's Encrypt webroot 自动续签）+ JWT / 网关凭证 | 维护期返回 `503`；SSE/ASR 客户端断线重连 |
| **Nginx (`duxue-api`)** | `duxue-web` / `api` | HTTP `127.0.0.1:3031` / `127.0.0.1:8000` | 同机回环 | 仅本机回环监听，不直连公网 | `proxy_buffering off` + 300s 超时支持流式响应 |
| **`duxue-web` (Next.js)** | `duxue-server api` | HTTP（Docker 外部网桥 `duxue-guardian-web-upstream` `172.30.31.0/29`） | 同机私有 Docker 网络 | 显式静态 IP（`.1` 网关 / 固定上游），`X-Forwarded-For` 仅信任可信边 IP | 服务端持有刷新令牌并串行续期，浏览器仅持 HttpOnly Cookie |
| **`api` / `worker` / `solving-worker`** | `math-engine` | JSON-RPC over Unix Domain Socket（只读挂载 `/run/math-engine`） | 同机内存/文件句柄 | `network_mode: none` + `read_only` + `cap_drop: ALL` | 沙箱超时或异常返回结构化失败，不阻塞主进程 |
| **`worker`** | `html-sandbox` | HTTP/JSON over Unix Domain Socket（`/run/html-sandbox/sandbox.sock`） | 同机私有卷 | `network_mode: none` + `mem_limit: 1536m` + 进程看门狗 | 生产缺失 Socket 直接报 `sandbox_transport`，**禁止回退本机 Chromium** |
| **`api` / `beat`** | **`worker` / `solving-worker`**（经 Redis） | Celery 协议（Redis `duxue:prod:celery` / `duxue:prod:solving`） | VPC 内网 `:6379` | `duxue_prod` 密码认证 + ECS 安全组 + `duxue:prod:` 前缀 | 课件入队失败返回 `503` 并标草稿失败/释放修订锁，**禁止 API 本机执行** |
| **`api` / `worker` / `solving-worker`** | `duxue-admin` | HTTP `http://172.27.54.16:3021/api/internal` | VPC 私网 | `Authorization: Bearer <AGENT_ADMIN_INTERNAL_TOKEN>` + 安全组限来源 IP | 每 30s 轮询热更新；启动预检要求实时连通，运行期异常降级读本机 `last-good.json` |
| **`duxue-admin`** | `executor` | HTTP Docker 内部网络 `:8011` | Schedule 同机私有网络 | 无业务 DB/Redis/OSS 凭据，仅内存 SQLite | 仅用于配置校验与沙箱调试，不接触生产业务数据 |
| **所有服务端节点** | RDS / Redis / OSS / ACR | TCP `:5432` / `:6379` / 内网 HTTPS | 深圳 VPC 内网 | 各自独立账号密码 / RAM 最小权限 + 安全组/白名单 | `/readyz` 探活 DB + Redis + Agent Release，任一异常返回 `503` |
| **App / 网关** | 阿里云 OSS | 公网 HTTPS 预签名 URL | 客户端直连 OSS | 短时效预签名（默认 300s），不经过 `duxue-api` 1 Mbps 带宽 | 极大减轻 API 带宽压力 |

#### 核心交互时序

```mermaid
sequenceDiagram
    autonumber
    participant User as 用户（App / Web）
    participant API as duxue-api (FastAPI)
    participant Redis as 阿里云 Redis (/0)
    participant Worker as duxue-computer (Celery)
    participant Sandbox as 同机无网沙箱 (UDS)
    participant RDS as 阿里云 RDS (PG)
    participant Admin as duxue-schedule (Admin)

    rect rgb(240, 247, 255)
        Note over API,Admin: ① 配置热同步（每 30s 后台轮询）
        API->>Admin: GET /api/internal/releases/active (VPC :3021 + Token)
        Admin-->>API: Active Release JSON + Digest
        API->>API: 原子写入本地 /app/var/admin/last-good.json
    end

    rect rgb(245, 252, 245)
        Note over User,Sandbox: ② 异步重任务（以互动课件生成/修订为例）
        User->>API: POST 生成/修订课件
        API->>RDS: 写入草稿/锁定修订状态
        API->>Redis: LPUSH duxue:prod:celery (仅传 ID，不传大体积载荷)
        alt Redis 异常
            API->>RDS: 标记失败 / 释放修订锁
            API-->>User: 503 courseware_queue_unavailable（绝不本机执行）
        else 入队成功
            API-->>User: 202 Accepted（前端轮询/SSE 看进度）
            Worker->>Redis: BRPOP duxue:prod:celery (prefetch=1, -c 1)
            Worker->>Sandbox: Unix Socket 预运行校验 HTML/数学（无外网）
            Sandbox-->>Worker: 校验结果
            Worker->>RDS: 持久化产物版本与最终状态
            Worker->>Redis: 更新进度缓存（TTL 3600s）
        end
    end
```

---

### 2.4 跨节点核心环境变量与 GitHub 配置约定

#### 三台 ECS `/home/duxue/duxue-server/.env.prod`（权限 `0600`，不提交 Git）

| 变量 | 生产取值约定 |
|---|---|
| `APP_ENV` / `DEPLOY_REGION` | `production` / `cn` |
| `DATABASE_URL` | 阿里云 RDS **内网**地址，库名 `duxue-prod` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | API 默认 `5` / `3`；Compose 中 `worker` 与 `solving-worker` 覆盖为 `2` / `1` |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` / `REDIS_USERNAME` / `REDIS_PASSWORD` | 阿里云 Redis 7.0 内网地址、`6379`、`0`、`duxue_prod`、独立密码（使用分项配置时留空 `REDIS_URL`） |
| `STORAGE_BACKEND` / `OSS_ENDPOINT_INTERNAL` | `oss` / `https://oss-cn-shenzhen-internal.aliyuncs.com` |
| `AGENT_CONFIG_SOURCE` / `AGENT_CONFIG_SOURCE_URL` | `admin` / `http://172.27.54.16:3021/api/internal` |
| `AGENT_ADMIN_INTERNAL_TOKEN` | 与 `duxue-admin` 一致的 ≥32 位随机密钥 |
| `AGENT_CONFIG_CACHE` | `/app/var/admin/last-good.json`（每台各自挂载 `./var/admin:/app/var/admin`） |

#### GitHub `production` 环境配置（仅允许 `main` 分支部署）

| 类型 | 名称 | 用途 |
|---|---|---|
| **Secret** | `DEPLOY_SSH_PRIVATE_KEY` | 三台 ECS 共用部署账号 `duxue` 的 SSH 私钥 |
| **Secret** | `ACR_USERNAME` / `ACR_PASSWORD` | 深圳 ACR 个人版固定访问凭证（发布镜像标签及三机 VPC 拉取） |
| **Variable** | `DEPLOY_KNOWN_HOSTS` | 三台 ECS 公网 IP 独立核实的 OpenSSH 主机公钥 |
| **Variable** | `ACR_REGISTRY` | `crpi-1wd75qgmlpdsj7o1.cn-shenzhen.personal.cr.aliyuncs.com`（公网访问） |
| **Variable** | `ACR_VPC_REGISTRY` | `crpi-1wd75qgmlpdsj7o1-vpc.cn-shenzhen.personal.cr.aliyuncs.com`（三机内网拉取） |
| **Variable** | `ACR_NAMESPACE` | `duxue-server` |

<a id="24-维护窗口发布目标流程"></a>

### 2.5 维护窗口发布流程

1. **查找镜像与三机并行准备（不停服）**：CN 构建在测试通过后将 6 个 `linux/amd64` 镜像按提交发布到深圳 ACR。Guardian Web 的容器冒烟通过后才发布提交标签。手动 `Deploy CN` 只从 ACR 解析已发布的镜像摘要，同组镜像必须来自同一个构建提交。任何一组缺失时停止。镜像齐备后，`scripts/deploy-cn.sh` 在 `beat` / `worker` / `api` 三机并行打包配置、从 ACR VPC 内网按精确 `@sha256:...` 拉取并验证 DB/Redis 连通性和三机 `backend` 哈希一致。准备失败时线上继续运行。
2. **开启维护并停服排空**：`api` 与 `beat` 写入 `/var/www/duxue-maintenance/active`（Nginx 返回 `503`）→ 停止 `beat` → 停止 `duxue-web` 与 `api` → 检查 `worker` 与 `solving-worker` 无在途/预取/计划任务且 Redis `duxue:prod:` 两队列与 `unacked` 为空后停止 Worker（队列未排空则中止发布，绝不清队列）。
3. **单点迁移与三机实时预检**：`duxue-schedule` 单点迁移管理库与业务库并启动新 `duxue-admin` → 三台节点各自使用新镜像运行 `AGENT_PREFLIGHT_REQUIRE_LIVE=1 python -m app.agent_specs preflight`，并校验三机返回的 Admin 配置摘要完全一致。
4. **有序启动与公网验收**：依次启动 `worker`（含沙箱与 `inspect ping`）→ `api` + `web`（校验本机 `/readyz` 与 `:3031`）→ `beat`（校验本机 Admin 健康后启动）→ 解除两机维护标记 → 公网 HTTPS 探测 `duxuelai.xyz/api/readyz`、`create.duxuelai.xyz/`、`admin.duxuelai.xyz/api/health`。
5. **失败处理**：启动或公网验收失败自动触发 `recover` 重新挂维护并停 `beat`；不自动回退数据库。排查修复后再手动解除维护标记。

---

## 三、当前架构的优缺点与演进边界

### 核心优点

| 维度 | 具体收益 |
|---|---|
| **成本极低** | 仅 3 台轻量 ECS（2×2C4G + 1×2C2G）+ 托管基础底座 + 免费 ACR 个人版，无 ALB、无 K8s 控制面开销 |
| **故障与性能隔离** | 重计算（1.5 GiB Chromium 沙箱、解题、VLM 批处理）完全隔离在 `duxue-computer`，不会拖慢或 OOM 击穿 `duxue-api`；2C2G `duxue-schedule` 纯控制面不被业务任务带崩 |
| **安全边界清晰** | 两个代码/渲染沙箱内核级无网（`network_mode: none`）；`duxue-computer` 零公网业务端口；`duxue-admin` 内部接口仅限 VPC 私网 + Token；客户端上传直走 OSS 预签名 |
| **发布极速且防错** | 深圳 ACR VPC 内网 + 三机并行拉取将 `deploy` 阶段从 **33 分钟压至 3 分钟内**；统一单版本发布杜绝 API 与 Worker 跨机代码/协议错位；未排空队列拒绝迁移 |
| **代码与运维简单** | 单代码库（Modular Monolith）+ Docker Compose Profile 按角色运行，无微服务拆包与跨库事务负担；付费 Batch 两阶段持久化防重复扣费 |

### 已知缺点与权衡

| 局限 / 风险 | 影响说明 | 当前缓解措施 |
|---|---|---|
| **单点 API / Web / Beat，无自动高可用** | 任一节点硬件故障或每次 `deploy-cn` 都会造成短暂全站不可用（约 1~2 分钟） | 测试与早期阶段可接受计划内低峰停服；数据全在托管 RDS/Redis/OSS，重建节点即可恢复 |
| **单并发 `-c 1` 下长任务可能阻塞同队列短任务** | `celery` 队列同时承载课件（1~3 分钟）与短维护任务，单槽位被长任务占用时会延迟短任务 | `prefetch=1` + 课件 `300s/360s` 软硬超时释放卡死槽位；独立解题已拆到 `solving` 队列 |
| **三端绑定全量发布** | `Deploy CN` 每次同时构建并停服更新 Server + Admin + Web，仅改前端文案时节奏偏慢 | 利用 GitHub Actions GHA 缓存 + ACR 增量层，单次总耗时可控；后续可按需支持独立静态/Web 发布 |
| **ACR 个人版无官方 SLA 且单仓限 200 Tag** | 极端情况下可能限流或维护 | 按提交保留镜像标签。定期清理超出回滚范围的标签，保留正在运行的摘要、最近可回滚版本及其依赖的各组构建标签 |
| **阿里云托管 Redis 账号无键级 ACL** | 同一实例内读写账号可跨逻辑库访问其他项目数据 | 仅自己信任的生产项目共享实例，测试环境强制隔离到开发者本机独立 Redis（`16380`） |
| **ECS 公网带宽 1 Mbps** | 服务端公网下载大文件或同步吐出大体积媒体受限 | 业务对象/图片全部走 OSS 预签名直传与内网 Endpoint；镜像拉取走 ACR VPC 内网 |

### 明确演进触发条件（何时升级，不提前过度设计）

- **何时引入 ALB + 第 2 台 `duxue-api`？** → 正式面向规模付费家庭、无法再接受几分钟低峰停服，或在线并发打满单台 2C4G 时。届时同步实施：`duxue-web` Session 与刷新锁迁入 Redis、解除可信代理静态 IP、进程内限流器迁入 Redis。
- **何时升级 `duxue-computer`（升配 2C8G / 扩第 2 台 / 拆 `maintenance` 队列）？** → 监控实测课件并发排队明显，或课件运行期间导致 Sprint 到期/晚报明显延迟时。
- **何时升级 ACR 企业版？** → 对发布链路提出正式 SLA 要求、需要多地域镜像自动同步或精细 RAM 仓库权限时。

---

## 四、运维操作手册与各子系统约定

### CI/CD 工作流总表

深圳生产 ECS 只允许通过 `Deploy CN` 统一维护窗口部署；合入 `main` 只自动测试与构建镜像，**不会自动重启线上服务**。

| GitHub Actions 显示名称 | 文件 | 触发条件 | 作用 |
|---|---|---|---|
| **`Deploy CN`** | `production-cn.yml` | 手动选择 `main`，输入 `check-cn` 或 `deploy-cn` | 解析 6 个已构建的 ACR 镜像 → 三机并行 VPC 内网预检及按需部署 |
| **`Build Server (CN)`** | `server-deploy.yml` | `duxue-server/**` 合入 `main` 或手动选择 `main` | 测试并构建推送 `duxue-server` / `duxue-math` / `duxue-html-sandbox` 至深圳 ACR |
| **`Build Admin (CN)`** | `admin-deploy.yml` | `duxue-admin/**` 等合入 `main` 或手动选择 `main` | 测试并构建推送 `duxue-admin` / `duxue-agent-executor` 至深圳 ACR |
| **`Build Guardian Web (CN)`** | `guardian-web-deploy.yml` | `duxue-web/**` 合入 `main` 或手动选择 `main` | 构建 `duxue-guardian-web`，容器冒烟通过后发布提交标签 |
| `Server CI` / `Admin CI` / `Guardian Web CI` | `*-ci.yml` | PR / 推送 | 仅跑单测、浏览器回归与构建验证，不部署 |
| `app-ci.yml` / `app-release.yml` | App 工作流 | PR / `main` 推送 | Flutter 测试、签名 APK、发布下载页与版本元数据至 OSS |
| `download-ci.yml` / `sites-pages.yml` | 静态站点工作流 | 下载页 / `sites/**` 变更 | 下载页回归 / 演示页发布至 GitHub Pages |

### 深圳维护窗口操作

ECS 经深圳 ACR 内网拉取 CN 镜像。CN 构建默认由 GitHub 托管 Runner 直推深圳 ACR，也可按下节切换到深圳 ACR 托管构建。US 服务端仍通过 `server-deploy-us.yml` 使用 GHCR。CN 构建与发布读取 GitHub 已有的 `ACR_REGISTRY`、`ACR_VPC_REGISTRY`、`ACR_NAMESPACE` 变量和 `ACR_USERNAME`、`ACR_PASSWORD` secrets。

#### 深圳 ACR 托管构建

三组测试通过后，GitHub Actions 从通过测试的提交生成各自的构建分支。ACR 在国内构建并推送 `cn-candidate`。Actions 核对镜像架构、源码提交、当次运行标识和摘要，Guardian Web 继续执行容器冒烟。通过后在同一个 ACR 仓库为已验证的镜像摘要发布提交标签，这一步只提交 manifest。ECS 发布继续使用原有 `check-cn` 和维护窗口流程。

在深圳 ACR 个人版的六个正式私有仓库分别绑定 `johanchow/duxue`，打开「代码变更自动构建镜像」，关闭「海外机器构建」。为每仓添加下表的 Branch 规则，镜像版本统一填 `cn-candidate`。Actions 首次写入各构建分支后，若控制台要求从列表选择分支，可据此添加规则，再重跑对应构建。不得在控制台手动为候选镜像打提交标签。

| ACR 仓库 | Branch | 构建上下文 | Dockerfile 文件名 |
|---|---|---|---|
| `duxue-server` | `acr-build-cn-server` | `/duxue-server/` | `Dockerfile` |
| `duxue-math` | `acr-build-cn-server` | `/duxue-server/` | `Dockerfile.cn-math` |
| `duxue-html-sandbox` | `acr-build-cn-server` | `/duxue-server/` | `Dockerfile.cn-sandbox` |
| `duxue-admin` | `acr-build-cn-admin` | `/duxue-admin/` | `Dockerfile` |
| `duxue-agent-executor` | `acr-build-cn-admin` | `/` | `Dockerfile.cn-executor` |
| `duxue-guardian-web` | `acr-build-cn-web` | `/duxue-web/` | `Dockerfile` |

- 生成分支由 Actions 写入，允许其更新这三个分支。源代码和 US 构建继续使用标准 Dockerfile。生成分支内的 Python、Node 基础镜像使用已和官方 `linux/amd64` manifest 摘要核对的镜像代理。升级基础镜像时同步更新 [构建脚本](../scripts/cn-managed-build.sh)。
- 配置好 ACR 后，将仓库级 Actions 变量 `CN_ACR_MANAGED_BUILD` 设为 `true`。手动从 `main` 运行三组 Build CN，确认每组都已发布提交标签，再运行 `check-cn` 验证摘要解析及三机内网拉取。遇到 ACR 克隆超时，等 ACR 中的任务结束，重新运行对应的 GitHub 构建。若需要恢复 GitHub Runner 直推，将变量设为 `false`。历史回滚要求 ACR 中保留整套镜像。
- 阿里云已公告逐步下线个人版代码源绑定和托管构建。当前实例试验已跑通，启用前在六个正式仓分别确认该能力可用。见 [个人版功能调整公告](https://www.alibabacloud.com/help/en/acr/product-overview/product-change-container-registry-acr-personal-edition-product-function-adjustment-announcement)。

#### 1. 日常零停服预检（推荐发版前或改配置后先跑）

在 GitHub Actions 点击 **`Deploy CN` → Run workflow → 分支 `main` → 输入 `check-cn`**，或命令行执行：

```bash
gh workflow run production-cn.yml --ref main -f mode=check-cn
```

* 效果：查找已构建的 ACR 镜像，三机并行从 ACR VPC 内网拉取并校验 `.env.prod.next` 的 DB/Redis 连通性；**不停服、不切配置、不迁移**。

#### 2. 正式维护窗口发布（停服约 1~2 分钟）

确认已选低峰窗口、无需要人工干预的长任务及必要备份后，在 GitHub Actions 点击 **`Deploy CN` → Run workflow → 分支 `main`**（**`version` 留空即部署 `main` 最新版本**；填写 ACR 已保留完整镜像的 `main` 历史 commit SHA 可选择该版本。缺镜像时在维护窗口前停止，`main` 最新版可以重跑相应 CN 构建），或执行：

```bash
# 部署 main 最新版本
gh workflow run production-cn.yml --ref main

# 回滚/部署到指定 main 历史版本
gh workflow run production-cn.yml --ref main -f version=26edb3ee

# 含不兼容 Agent 配置契约升级时：先零停服 stage-promotion 暂存目标快照，再带 promote_digest 自动在维护窗口内激活
gh workflow run production-cn.yml --ref main -f promote_digest=<64位配置SHA-256>
```

* 当传入 `promote_digest` 时，`deploy-cn.sh` 会在 `beat migrate`（新 Admin/Executor 启动）之后、三机 `preflight` 之前自动执行 `activate-promotion --digest <sha256> --region cn --min-instances 0 --wait-seconds 0`，并校验三机 `preflight` 摘要与之完全一致。

* **发布完成后核对**：公网 `https://duxuelai.xyz/api/readyz`、`https://create.duxuelai.xyz/`、`https://admin.duxuelai.xyz/api/health` 均返回 `200`，并在 Admin 核对配置回执与两队列消费正常。

#### 3. 常用三机只读巡检命令（本地执行，使用 `./ali-ecs.pem`）

```bash
# 1) 检查三个公网入口健康状态
for url in duxuelai.xyz/api/readyz create.duxuelai.xyz/ admin.duxuelai.xyz/api/health; do
  curl --noproxy '*' -sS --max-time 10 -o /dev/null -w '%{url_effective} -> %{http_code}\n' "https://$url"
done

# 2) 检查三机当前版本指针、容器运行状态与内存/Swap 余量
for ip in 47.112.196.243 47.112.208.176 47.107.176.107; do
  echo "=== $ip ==="
  ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=~/.ssh/duxue_known_hosts \
    -o IdentitiesOnly=yes -i ./ali-ecs.pem duxue@$ip \
    'echo "release: $(readlink ~/current-cn)"; free -h | sed -n "1,3p"; docker ps --format "table {{.Names}}\t{{.Status}}"'
done
```

#### 4. 发布中断后的恢复操作

1. 查看失败日志停在哪个步骤（`prepare` 阶段失败不影响线上，修复后直接重跑；`fence` 之后失败会保持维护 `503` 且 `beat` 处于停止状态）。
2. 检查各机实际运行镜像、数据库迁移版本与维护标记：
   - 每次发布目录保存在 `/home/duxue/releases/<SHA>-<run>-<attempt>/`，`~/current-cn` 为单机启动指针。
   - **禁止在已执行不兼容数据库迁移后自动回退旧镜像**；应优先修复当前版本，或在确认后从 RDS 备份恢复。
3. 确认服务与数据恢复正常后，手动删除 `duxue-api` 与 `duxue-schedule` 的 `/var/www/duxue-maintenance/active` 解除维护（`prepare` 遇到残留 `active` 标记会主动中止，防止误覆盖）。

#### 5. 节点初始化与证书续期约定

- **部署固定约定**：部署用户 `duxue`、SSH 端口 `22`、Server 目录 `/home/duxue/duxue-server`、Web 目录 `/home/duxue/duxue-web`、Admin 目录 `/home/duxue/duxue-admin`。
- **Nginx 模板与维护目录**：API 安装 [api.nginx.conf](../duxue-server/deploy/api.nginx.conf) 与 [create.nginx.conf](../duxue-web/deploy/create.nginx.conf)，Schedule 安装 [admin.nginx.conf](../duxue-admin/deploy/admin.nginx.conf)（HTTP `/api/` 返回 `308` 转 HTTPS）。两机均需 `/var/www/duxue-maintenance` 目录（`duxue` 可写、Nginx 可遍历），Schedule 另以 `legacy` 文件封住旧单机 API/Web 入口。可用 `python3 scripts/check-cn-nginx.py` 验证回环入口。
- **TLS 证书自动续期**：`duxuelai.xyz` 与 `create.duxuelai.xyz` 共用证书（不启用 `www`），已切换为 `webroot`（`/var/www/letsencrypt`）并启用 `certbot.timer`，模拟续签已通过。重建 API 机时执行：
  ```bash
  certbot reconfigure --cert-name duxuelai.xyz --authenticator webroot \
    --webroot-path /var/www/letsencrypt --preferred-challenges http \
    --deploy-hook 'nginx -t && systemctl reload nginx'
  certbot renew --cert-name duxuelai.xyz --dry-run --run-deploy-hooks
  ```

### Guardian Web 正式部署

- 入口为 `https://create.duxuelai.xyz/`，A 记录指向 `duxue-api`（`47.112.196.243`），Nginx 终止 TLS（300s 超时、`proxy_buffering off`、最大请求体 `10m`）反代至 `127.0.0.1:3031`。
- 固定 Compose 项目名 `duxue-guardian-web`，通过外部网络 `duxue-guardian-web-upstream`（`172.30.31.0/29`）访问本机 FastAPI，命名卷持久化单实例会话。

### Admin正式站点

- 入口为 `https://admin.duxuelai.xyz/`，运行在 `duxue-schedule`（`47.107.176.107`），部署目录 `/home/duxue/duxue-admin`，Nginx 终止 TLS 并**严格拒绝公网 `/api/internal/`**（返回 `404`）。
- 独立管理库 `duxue-admin-prod`；Python `executor` 仅在 Docker 内部 `:8011` 提供校验与调试，使用内存 SQLite，不接触业务库。
- **生产配置晋升**：`scripts/promote_prod_config.sh` 的 `PROD_ECS_SSH` 指向 Schedule，从 `~/current-cn` 读取镜像和 Compose，`--wait-deploy` 等待 `Deploy CN` 完成；维护期间禁止晋升。

### Guardian 双端发码人机验证

- 采用阿里云验证码 2.0（中国内地 Web / App 两个正式场景）；FastAPI 使用仅授予 `yundun-afs:VerifyCaptcha` 权限的专用 RAM AccessKey 验签，验签失败或服务不可用时不发短信/邮件。
- App 默认加载 `https://create.duxuelai.xyz/auth-captcha`（本地调试支持 `adb reverse tcp:3031 tcp:3031`）。

### Guardian APK 与下载页发布

- 公开下载入口：`https://download.duxuelai.xyz/`（阿里云 OSS Bucket `duxue-download-page`，专用 RAM 用户 `duxue-download-publisher` 仅具该 Bucket 读写权限）。
- **官网演示视频**：遵循 **本地预览 → 用户确认 → PR 合入 `main` → 自动发布**，不可变媒体清单归属 `download-page/demo-assets.json`。

#### App 版本管理

- **版本名**以 `duxue-app/pubspec.yaml` 的 `version` 为唯一来源；**构建号**由 `app-release.yml` 的 `GITHUB_RUN_NUMBER` 覆盖；历史版本化 APK 不可覆盖，`index.html` 与 `latest.json` 禁用缓存。

### 本地调试与测试环境约定

| 环境 | PostgreSQL | Redis 逻辑库 | Celery 键与频道前缀 |
|---|---|---|---|
| **生产** | `duxue-prod` | 阿里云 Redis `/0`（专用账号 `duxue_prod`） | `duxue:prod:` |
| **本地调试** | `duxue-test` | 本机独立测试 Redis `/1`（`127.0.0.1:16380`，账号 `duxue_test`） | `duxue:test:`（`result_expires=3600`） |

- 共享云 Redis 实例按项目登记逻辑库编号：读学生产占用 `/0`，云端 `/1` 保留不用；后续同信任域生产项目可分配 `/2`，测试环境不得接入生产云实例。Redis Pub/Sub 不按逻辑库隔离，频道必须带 `settings.redis_key_prefix`。
- **本地启动测试 Redis**：本机安装 `redis-server` 后，在 `duxue-server` 目录执行 `.venv/bin/python scripts/start_local_redis.py`（重启电脑后重跑一次）。脚本仅监听回环 `16380`，数据存 `~/.local/share/duxue/redis-test`，认证通过后自动更新 `.env`；不要对共享 `duxue-test` 库同时运行多个 Beat。
- `settings.py` 启动时校验环境、数据库、Redis 专用账号、密码与逻辑库的配对，防止本地 `.env` 误连生产库。

---

<a id="三当前需要改造的事项checklist"></a>

## 五、实施状态与剩余待办（Checklist）

### 已完成并上线验收 ✅

- [x] **1. 接入阿里云托管 Redis 7.0 并下线单机 `duxue-redis`**
  - 三机私网认证、逻辑库 `/0`、`duxue:prod:` 命名空间及生产两队列实际消费均已验收通过；旧单机 `duxue-redis` 已停用（暂保留历史数据）。
- [x] **2. 双队列执行基线**
  - `worker`（`-Q celery -c 1`）与 `solving-worker`（`-Q solving -c 1`）均部署在 `duxue-computer`；`prefetch=1`、`result_expires=3600`、课件软/硬超时 `300s/360s`、容器退出宽限 `390s`；未全局开启 `acks_late`/`reject_on_worker_lost`。
- [x] **3. 定时任务并发领取与付费批次防重提**
  - 记忆消费、信号演进、帧清理、批次轮询使用 `FOR UPDATE SKIP LOCKED` 且同事务提交；付费 Batch 先落 `submitting` + 关 SDK 重试 + `ds_name=duxue-<batch_id>` 对账标识。
- [x] **4. 三节点 Compose 角色拆分与 Admin 私网端口暴露**
  - Server 已拆为 `api` / `worker` / `beat` / `tools` 四个 Profile，`html-sandbox` 仅挂 `worker`；Admin 在 Schedule 叠加 `deploy/docker-compose.schedule.yml` 仅对 VPC 私网开放 `:3021`；Worker 已接入心跳文件健康检查。
- [x] **5. 三节点切流、HTTPS 自动续期与深圳 ACR 内网并行拉取**
  - 2026-12-23 完成三机初始化、RDS 内网切换、DNS 切换、双域 webroot 证书续签演练；`Deploy CN` 接入深圳 ACR 个人版与三机并行拉取，[预检 Run #51245674426](https://github.com/johanchow/duxue/actions/runs/51245674426) 冷拉总耗时 **3 分 10 秒**（原串行 GHCR 为 33 分 22 秒）。
- [x] **6. 生产课件禁止静默降级**（Redis 不可用启动报错；入队失败返 `503` 并标失败/释放修订锁，绝不在 API 本机执行）
- [x] **7. 分离 `/health` 存活与 `/readyz` 就绪探针**（校验 DB + Redis + 已加载 Agent Release）
- [x] **8. PostgreSQL 连接池约束与 API 优雅停机**（API `5+3`、Worker 各 `2+1`；Uvicorn `60s` / 容器 `75s`）

### 剩余待办（线上运维收尾）⏳

- [ ] **9. 导入并验证核心运维告警**
  - 模板已落库 [`ops/observability/grafana/alerts/duxue-server.yaml`](../ops/observability/grafana/alerts/duxue-server.yaml)（指标口径见[可观测性](observability.md#41-duxue-serverfastapi--celery)）；待在 Grafana 恢复可访问后核对数据源 UID、通知路由与维护期静默并导入验证（覆盖：ECS 内存/Swap/OOM、两队列积压与等待时间、任务失败率、`mark_offline_devices` 调度停摆、云 Redis 内存 75% 与 RDS 连接数/CPU）。
- [ ] **10. 线上演练与细项加固**
  - 使用新版 `Deploy CN`（ACR 内网并行版）执行一次完整 `deploy-cn` 自动维护发布，核验三机线上容器均切换为 ACR 镜像及 Admin 回执。
  - 在 `duxue-server/app/workers/redis_config.py` 补齐阿里云托管 Redis 长连接保活参数（`socket_keepalive`、`health_check_interval`、`visibility_timeout`）。
  - 根据一周真实运行内存峰值，为 `worker` / `solving-worker` 补齐 `mem_limit`。
  - 确认稳定无回溯需求后，经确认清理 Schedule 上已停用的旧 `duxue-redis` 数据与旧 Nginx 备份 `/etc/nginx/before-split.5sdylk`。
