# 读学系统 — 部署架构与发布规范

> 本文定义深圳三节点目标架构与发布规范。仓库已提供 `production-cn.yml` 维护窗口入口，尚未完成首次三机切换。第三章勾选项仅表示仓库实现，不代表线上验收。

---

## 一、部署原则

按[项目约定](../AGENTS.md#铁律不可违反)，测试期只维护当前契约。发布选在无用户使用的维护窗口，上线后也接受短暂停机。不引入 K8s、蓝绿切流、滚动发布或常驻备用 API。

1. **有状态底座全部托管，容器内不自建数据库与缓存**
   - PostgreSQL、Redis、对象存储均使用阿里云托管服务（RDS、云数据库 Redis 7.0 主备版、OSS），把主备切换、持久化、备份与硬件故障隔离交给云厂商。
   - **选型红线**：云 Redis 必须使用支持完整命令集（`BRPOP`、Lua、Pub/Sub）的**标准主备版**，禁止使用命令受限的 Tair Serverless KV。
2. **在线流量与重计算异步任务物理隔离**
   - 在线 HTTP / SSE / WebSocket（ASR）请求与耗时长的异步任务（Playwright 课件渲染、解题、VLM 观察分析）部署在不同 ECS，避免重任务 CPU/内存尖峰拖慢或 OOM 击穿在线 API。
3. **调度全局单点、Worker 可横扩、任务必须幂等**
   - `celery beat` 全局只运行 **1 个实例**（或未来升级基于 Redis 锁的主备调度器），避免定时任务重复派发。
   - 不假定消息只执行一次或一定重投。数据库并发领取需原子互斥，任务中断后按持久化状态核对；付费请求结果未知时先对账。
4. **安全沙箱按需 Sidecar，坚持内核级断网隔离**
   - `html-sandbox` 与 `math-engine` 保持 `network_mode: none` + `read_only: true` + `cap_drop: [ALL]`，仅通过同机本地 Unix Domain Socket 通信，不改造成跨机 TCP 服务。
   - **按实际调用链精简部署**：`html-sandbox`（1.5 GiB）仅用于异步课件渲染，**只在 Worker 节点部署**；`math-engine`（轻量化）在 API 同步答疑与 Worker 异步解题中均会调用，在两个节点各跑一个无状态 Sidecar。
5. **内网通信与最小公网暴露面**
   - 节点之间、节点到 RDS / Redis / OSS 全部走**同 VPC 内网地址**（免公网流量费、低延迟）。
   - Worker 节点不暴露任何业务公网端口；Admin 内部配置接口（`/api/internal/`）仅对 VPC 私网开放，公网 Nginx 一律拒绝。
6. **停服后单点迁移**
   - 测试期允许不兼容的 Schema 变更，保留版本化迁移和恢复路径。业务库由 Schedule 单次执行 `alembic upgrade head`，管理库独立迁移。旧进程停止后才改库，不能假设旧镜像能读新库。

---

## 二、多节点部署架构

### 2.1 三节点目标架构图

全部计算与托管资源均位于 **阿里云 华南1（深圳） · VPC `vpc-wz9qrngh6gifk6fugxx3y`**：

```mermaid
flowchart TB
    subgraph Client["公网用户与设备"]
        App["读学 App / 浏览器"]
        Gateway["家庭采集网关<br/>(duxue-gateway)"]
    end

    subgraph VPC["阿里云 华南1（深圳） · VPC vpc-wz9qrngh6gifk6fugxx3y"]
        subgraph ECS1["① duxue-api（2C4G · Ubuntu 24.04 · 47.112.196.243）"]
            Nginx1["Nginx (443 HTTPS / WSS / SSE)"]
            Web["duxue-web (Next.js :3031)"]
            API["duxue-server api (FastAPI :8000)"]
            Math1["math-engine Sidecar<br/>(network_mode: none)"]
            Nginx1 --> Web & API
            Web -- "本机 Docker 内网" --> API
            API -. "Unix Socket" .-> Math1
        end

        subgraph ECS2["② duxue-computer（2C4G · Ubuntu 24.04 · 私网 172.27.48.1）"]
            Worker["celery worker (-Q celery)"]
            Solver["solving-worker (-Q solving)"]
            Sandbox["html-sandbox Sidecar<br/>(Playwright · 1.5GiB · 无网)"]
            Math2["math-engine Sidecar<br/>(无网)"]
            Worker -. "Unix Socket" .-> Sandbox
            Worker & Solver -. "Unix Socket" .-> Math2
        end

        subgraph ECS3["③ duxue-schedule（2C2G · Ubuntu 26.04）"]
            Nginx3["Nginx (admin.duxuelai.xyz :443)"]
            Admin["duxue-admin (:3021)<br/>+ executor (:8011)"]
            Beat["celery beat（全局唯一）"]
            Migrate["alembic upgrade head<br/>（发版单次迁移入口）"]
            Nginx3 --> Admin
        end

        subgraph Managed["阿里云全托管底座（全部走 VPC 内网）"]
            RDS[("阿里云 RDS PostgreSQL<br/>duxue-prod + duxue-admin-prod")]
            Redis[("阿里云 Redis 7.0 标准主备版<br/>Celery Broker · 缓存 · 状态 · 限流")]
            OSS[("阿里云 OSS<br/>业务 Bucket + 摄像头 Bucket")]
        end
    end

    subgraph External["外部云服务 / SaaS"]
        AI["大模型 / ASR / TTS / LiveTalk<br/>(DashScope · Bedrock)"]
        AuthSvc["阿里云人机验证 Captcha · 短信 PNVS"]
        Obs["可观测性（Grafana / Loki / Tempo / Langfuse）"]
    end

    App -- "HTTPS / WSS<br/>duxuelai.xyz · create.duxuelai.xyz" --> Nginx1
    Gateway -- "HTTPS" --> Nginx1
    App & Gateway -. "公网预签名 URL 直传/下载" .-> OSS

    API & Worker & Solver & Admin & Migrate -- "VPC 内网 5432" --> RDS
    API & Worker & Solver & Beat -- "VPC 内网 6379" --> Redis
    API & Worker & Solver -- "OSS 内网 Endpoint" --> OSS
    API & Worker & Solver -- "VPC 私网 :3021 + Internal Token<br/>(每 30s 拉取 Agent Release)" --> Admin

    API & Worker & Solver --> AI
    API --> AuthSvc
    API & Worker & Solver & Beat --> Obs
```

### 2.2 基础设施与节点职责清单

#### 托管云资源（直接购买，免维护）

| 资源 | 规格 / 用途 | 连接方式 |
|---|---|---|
| **阿里云 RDS PostgreSQL** | 主备高可用版；承载业务库 `duxue-prod` 与管理库 `duxue-admin-prod` | VPC 内网 `5432`，白名单放行 3 台 ECS 私网段 |
| **阿里云 Redis 7.0** | 云原生标准版（1 GB，1 主 1 备）；承载 Celery Broker、课件状态缓存、限流与未来 Web Session | VPC 内网 `6379`，DB `/0`，密码认证 + ECS 安全组授权 |
| **阿里云 OSS** | 业务对象 Bucket、摄像头帧 Bucket（`OSS_BUCKET_CAMERA`）、公开下载页 Bucket（`duxue-download-page`） | 服务端走深圳内网 Endpoint（`oss-cn-shenzhen-internal.aliyuncs.com`）；客户端走公网预签名 URL 直传 |

#### 自建 ECS 节点（3 台按职责拆分）

| 节点名称 | 规格与系统 | 对外域名 | 运行容器 | 关键资源与安全配置 |
|---|---|---|---|---|
| **`duxue-api`** | 2C4G `ecs.e-c1m2.large`<br/>Ubuntu 24.04 | `duxuelai.xyz`<br/>`create.duxuelai.xyz` | `Nginx`、`duxue-web`、`duxue-server api`、`math-engine` | 不部署 `html-sandbox`（省 1.5 GiB 内存）、不跑 Worker/Beat；开启 **4G Swap**；公网仅开 `80/443`。 |
| **`duxue-computer`** | 2C4G `ecs.e-c1m2.large`<br/>Ubuntu 24.04 | 无 | `worker` (`-Q celery -c 1`)、`solving-worker` (`-Q solving -c 1`)、`html-sandbox`、`math-engine` | 公网不开任何业务端口；**必须开启 4G Swap**；`html-sandbox` 保持 `mem_limit: 1536m`。 |
| **`duxue-schedule`** | 2C2G Ubuntu 26.04 | `admin.duxuelai.xyz` | `Nginx`、`duxue-admin`、`executor`、`celery beat` | 全局唯一 Beat 与迁移执行机；公网业务仅开 `443`（拒绝 `/api/internal/`）；**VPC 私网对另外两台放行 `3021`** 供拉取配置；切换完成后下线本机旧 `duxue-redis` 容器。 |

2026-12-23 核实的公网 / 私网地址（三机均已通过本机 `duxue` 账号严格主机校验 SSH 登录）：
- API：`47.112.196.243` / `172.27.48.2`。
- Computer：`47.112.208.176` / `172.27.48.1`。
- Schedule：`47.107.176.107` / `172.27.54.16`。

### 2.3 跨节点核心环境变量约定

3 台 ECS 的 `/home/duxue/duxue-server/.env.prod`（权限 `0600`，不提交 Git）须保持底座配置一致：

| 变量 | 生产取值约定 |
|---|---|
| `APP_ENV` | `production` |
| `DATABASE_URL` | 阿里云 RDS 内网地址，库名 `duxue-prod` |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` / `REDIS_USERNAME` / `REDIS_PASSWORD` | 阿里云 Redis 7.0 内网地址、`6379`、[逻辑库与专用账号](#本地调试与测试环境约定)、独立密码。使用分项配置时留空 `REDIS_URL` |
| `STORAGE_BACKEND` | `oss`（多节点生产严禁使用 `local`） |
| `OSS_ENDPOINT_INTERNAL` | `https://oss-cn-shenzhen-internal.aliyuncs.com` |
| `AGENT_CONFIG_SOURCE` | `admin` |
| `AGENT_CONFIG_SOURCE_URL` | `http://172.27.54.16:3021/api/internal` |
| `AGENT_ADMIN_INTERNAL_TOKEN` | 与 `duxue-admin` 一致的 ≥32 位随机密钥 |
| `AGENT_CONFIG_CACHE` | `/app/var/admin/last-good.json`（每台各自持久化本地目录 `./var/admin:/app/var/admin`） |

### 2.4 维护窗口发布（目标流程）

1. **窗口前准备**：确定同一批次的镜像摘要、配置与迁移版本，在各机提前拉取并检查依赖连通性。涉及不兼容变更时同步准备 Web、App、网关等受影响端；确认备份、恢复步骤和窗口时长。准备失败不动运行版本。
2. **停止新任务**：公网入口进入维护状态（503），停止唯一 Beat，关闭 API、Web 和其他生产者；保留 Worker 及其依赖，核对在途、已预取、延迟和排队任务。排空或逐项确认可恢复后再停 Worker、沙箱及需更新的 Admin。无人在线不代表后台无任务；无法安全排空则推迟迁移。
3. **迁移与预检**：按第一章执行所需迁移。先启动或确认 Admin 与 executor，就绪后核对目标 Active Release。各使用配置的节点分别用目标镜像及本机挂载运行 `python -m app.agent_specs preflight`，核对版本与摘要、预热 `last-good.json`，不能用 Schedule 的结果代替其他节点。
4. **启动与验收**：先启动本机沙箱，再启动两个 Worker、API 和 Web。通过内网或本机验证就绪、两队列实际消费、配置加载与关键请求；最后启动唯一 Beat，确认调度正常后解除维护。仅更新独立静态资源不要求整站停服。
5. **失败处理**：停服后验收失败保持维护，停止继续派发。若未改变数据契约，可恢复上一组镜像与配置；否则优先修复当前版本，必要时经确认恢复匹配的备份和镜像，禁止仅自动回退旧镜像或自动降库。

**首次拆机**：按上述顺序停止原单机服务，核对旧 Redis 的任务与业务状态后，统一切换托管 Redis，无双写或旧消息适配。测试 Web 会话可重新登录；不默认清库、删卷或丢弃未完成任务。提前核对 DNS TTL 与证书，新入口通过指定域名的本机冒烟后再改两条 A 记录；旧入口在缓存过渡期仅返回维护提示。DNS 生效时间与日常重启窗口分开估算。

---

## 三、当前需要改造的事项（Checklist）

### P0：3 节点上线必改（本次落地优先完成）

- [ ] **1. 接入阿里云托管 Redis 7.0 并下线单机 `duxue-redis`**
  - 已绑定深圳 ECS 安全组，未申请公网地址。三机均用专用账号通过私网验证 AUTH、SELECT 0、PING、临时队列 LPUSH/BRPOP、EVAL、SUBSCRIBE。尚未验证生产 Celery 实际消费。
  - 三机 `~/.config/duxue/redis-prod.env` 已并入 §3 第 5 项的候选文件，服务不会自动读取。按 §2.4 排空旧服务后再切换，删除旧数据需单独确认。
- [x] **2. 双队列执行基线（仓库配置，非线上验收）**
  - `celery` 承载课件、观察、报告和定时任务；`solving` 只处理独立解题。两个 Worker 均按 §2.2 部署，Schedule 不消费业务队列。仅当实测短任务等待影响业务且资源足够时再考虑 `maintenance`。
  - 预取倍率 1，启动重连，结果保留 1 小时（测试 Redis 前缀不变）。仅课件生成与修订使用 300s 软、360s 硬超时；Compose 给 Worker 390s 退出宽限，其他长任务发版前仍需排空。未全局开启晚确认或进程丢失重投，先逐任务验证幂等和计费恢复。
- [x] **3. 定时任务并发领取与批次防重提（仓库基线）**
  - 记忆事实逐条领取、保存点回滚；信号演进、帧清理及批次领取使用 PostgreSQL `FOR UPDATE SKIP LOCKED`。报告与批次完成状态同事务提交。
  - 提交付费 Batch 前先持久化 `submitting` 及帧归属，关闭创建请求的 SDK 重试。长时间停在该状态的批次按供应商 `ds_name=duxue-<本地批次ID>` 核对；确认已受理才回填供应商 ID 并转 `submitted`，无法确认时禁止自动重提。该保护不覆盖超时后逐帧实时推理的跨进程崩溃重放。
- [ ] **4. 拆分 Docker Compose 节点角色 & 暴露 `duxue-admin` 私网配置端口**
  - Server 以 `docker-compose.yml` 为基础：`--profile api` 叠加 math 和 guardian-web，`--profile worker` 叠加 math 和 sandbox，`--profile beat` 不叠加。迁移单独指定 `--profile tools run --rm migrate`。API 仅绑定本机 `8000`，生产未配置 HTML 沙箱 socket 时拒绝本机执行。
  - Admin 仅在 Schedule 叠加 `deploy/docker-compose.schedule.yml`，设置 `ADMIN_VPC_IP` 为该机实际私网 IPv4，保留本地回环给 Nginx，禁止使用通配地址。安全组仅允许 API 与 Computer 私网 IP 访问 3021。
  - 两个 Worker 复用 Celery 心跳更新本机文件，Compose 检查其新鲜度，不额外启动应用进程。心跳不能证明执行槽可用；仍须实测两队列消费和内存峰值后设置内存上限，验证 Admin 私网连通与公网拒绝。
- [ ] **5. 三节点初始化与维护窗口发布**
  - **已实现**：`.github/workflows/production-cn.yml`、`scripts/sync-cn-acr.sh`、`scripts/deploy-cn.sh` 与 `scripts/deploy-cn-node.sh`。三端自动构建推 GHCR，不独立部署；CN 维护窗口发布前由 Runner 并行将 6 个镜像摘要同步至阿里云深圳 ACR 个人版（固定标签 `:cn-latest` 避免触达 200 Tag 上限），三台 ECS 并行从 ACR VPC 内网（`ACR_VPC_REGISTRY`）按精确 `@sha256:...` 摘要拉取。
  - **GitHub `production` 镜像仓库配置**：Variables 设 `ACR_REGISTRY`、`ACR_VPC_REGISTRY`、`ACR_NAMESPACE`；Secrets 设 `ACR_USERNAME`、`ACR_PASSWORD`。
  - **改造**：
    - 已验证：API 和 Computer 已安装 Ubuntu 官方软件源的 Docker Engine 29.1.3、Compose 2.40.3，开机自启，Swap 各约 4 GiB。两机 `duxue` 可访问 Docker，三机私网 ICMP 互通。GitHub `production` 的 `DEPLOY_KNOWN_HOSTS` 已回读核对三条主机指纹。
    - 2026-12-23 预检：三机 `~/duxue-server/.env.prod.next`、Schedule `~/duxue-admin/.env.prod.next`（均为 `0600`）已准备，使用同一 RDS 实例的内网地址。通过各机 SSH 转发验证业务库只读 `SELECT 1`，Schedule 另验管理库。各角色实际 Compose 叠加文件通过 `config --quiet`（镜像名为占位值），API 的 Web 专用网络已创建。
    - 候选文件不自动生效。首次拆机前复核原配置是否有更新；按 §2.4 排空并停服、备份现有配置后，才在相同目录将候选文件切为 `.env.prod`。旧 Schedule 配置仍引用公网 RDS，勿提前关闭公网地址。
    - 2026-12-23 首发：GitHub `production` 仅允许 `main`，[三机预检](https://github.com/johanchow/duxue/actions/runs/51218092342) 成功后用同一批镜像手动完成切换。三机 Admin 配置摘要一致，两个队列均实测消费，Beat 调度正常。主域和 `create` 已切至 API，Admin 保持原址，三个公网入口均返回 200。旧机 `legacy` 保持关闭旧入口，旧 Redis 已停且保留数据，Nginx 备份在 `/etc/nginx/before-split.5sdylk`。
    - 待演练：完整 `deploy-cn` 自动发布、预检失败和迁移后恢复；核对 Admin 回执。

- [x] **6. 生产课件禁止静默降级**
  - `APP_ENV=production` 下课件存储初始化要求 Redis 可用。生成或修订入队异常返回 503，不在 API 本机执行；尝试标记草稿失败或释放修订锁。网络异常不证明消息未送达，重投前核对任务和持久化状态。
- [x] **7. 分离存活与就绪探针**
  - `/health` 仅检查存活；Compose 使用 `/readyz` 检查数据库查询、Redis PING 和已加载的 Agent 配置，未就绪返回 503。配置版本一致性另按 §2.4 核验。
- [x] **8. PostgreSQL 连接池与长连接退出基线**
  - `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` 每进程默认 5/3，Compose 两个 Worker 各设 2/1。上线前按实际进程数、管理库及其他连接核对 RDS 余量。Uvicorn 等待 60s，容器宽限 75s，允许 SSE、ASR 断线后重连。
- [ ] **9. 配置核心运维告警**
  - 已提供[队列积压、等待、失败率及调度链路告警模板](../ops/observability/grafana/alerts/duxue-server.yaml)，指标口径见[可观测性](observability.md#41-duxue-serverfastapi--celery)。上线需核实 Prometheus 指标名、环境标签、数据源 UID、通知路由和维护期静默，导入后验证告警与恢复。
  - ECS 可用内存、持续换页、容器 OOM 与异常重启。
  - 两队列积压长度及入队到开始执行的等待时间；课件运行期间重点核对 Sprint 到期延迟、晚报准点率，不能仅凭 `LLEN` 判断是否阻塞。
  - Celery 任务失败率与超时率（硬超时需另接 Worker 进程日志）。
  - `mark_offline_devices` 连续 3 分钟未成功执行时排查 Beat、Broker、Worker 和指标上报链路，不能据此直接认定 Beat 宕机。
  - 阿里云 Redis 内存使用率（75% 告警）与 RDS 连接数/CPU 告警

### 暂不实施

三台机器只做职责隔离，不提供 API 冗余。只有明确需要多实例时，才评估 ALB、第二台 API、共享 Web 会话与刷新锁、可信代理链和跨实例限流。

---

## 四、各子系统发布与基础设施约定

### CI/CD 工作流总表

下表为本版本合入 `main` 后的触发方式。深圳 ECS 只允许统一维护窗口入口部署，App 和海外工作流独立。

| 工作流 | 触发条件 | 结果 |
|---|---|---|
| `server-ci.yml` | Server 相关 PR | Pytest、数学沙箱烟测、构建镜像 |
| `production-cn.yml` | 仅手动选择 `main`，确认 `check-cn` 或 `deploy-cn` | 同一提交调用以下三个构建，将 6 个镜像并行同步至深圳 ACR，再三机并行从 VPC 内网预检/拉取并执行维护窗口部署 |
| `server-deploy.yml` | Server 相关 `main` 推送或统一入口调用 | 测试并发布 Server 和两个沙箱镜像 |
| `guardian-web-ci.yml` | Web 相关 PR / 推送 | 单测、生产构建、会话重启与浏览器回归 |
| `guardian-web-deploy.yml` | Web 相关 `main` 推送或统一入口调用 | 推 GHCR 镜像并执行镜像冒烟 |
| `admin-ci.yml` | Admin 相关 PR / 推送 | PostgreSQL 约束/权限测试、类型检查与 Next.js 构建 |
| `admin-deploy.yml` | Admin 相关 `main` 推送或统一入口调用 | 测试并发布 Admin 与 executor 镜像 |
| `app-ci.yml` / `app-release.yml` | App PR / `main` 推送 | Flutter 测试、签名 APK、发布下载页与版本元数据至 OSS |
| `download-ci.yml` / `sites-pages.yml` | 下载页 / `sites/**` 变更 | 下载页回归 / 演示页发布到 GitHub Pages |

**固定约定**：
- 部署用户 `duxue`、SSH 端口 `22`、Server 部署目录 `/home/duxue/duxue-server`、Web 目录 `/home/duxue/duxue-web`、Admin 目录 `/home/duxue/duxue-admin`。
- 镜像统一托管在 `ghcr.io/<owner>/<service>:<git-sha>`；ECS 仅拉取镜像，不本地构建业务镜像。

### 深圳维护窗口操作

1. GitHub `production` 环境仅允许 `main`，配置 Secret `DEPLOY_SSH_PRIVATE_KEY`，变量 `DEPLOY_KNOWN_HOSTS` 放三台公网 IP 对应、独立核实的 OpenSSH 主机公钥行。三机授权同一部署公钥。仓库的 `GITHUB_TOKEN` 须能读取六个 GHCR 包，节点只在拉取期间使用临时 Docker 登录目录。
2. 三机准备 §2.3 配置，Schedule 另备 `duxue-admin/.env.prod`。API 建立外部 Docker 网络 `duxue-guardian-web-upstream`（`172.30.31.0/29`，网关 `.1`），按需放置 `duxue-web/web.env`。API 和 Schedule 创建目录 `/var/www/duxue-maintenance`，部署用户可写、Nginx 可遍历。API 安装 [API](../duxue-server/deploy/api.nginx.conf) 与 [Web](../duxue-web/deploy/create.nginx.conf) 模板，Schedule 安装 [Admin](../duxue-admin/deploy/admin.nginx.conf) 模板。新模板的 HTTP `/api/` 返回 308 转 HTTPS。用 `python3 scripts/check-cn-nginx.py` 验证回环入口；真实站点另验 `nginx -t`、证书与维护响应。
   - 新 API 初始化留有 `active`，`prepare` 遇到此标记会中止。首次发布仅在确认新机未承接流量、旧入口仍受保护且不是失败恢复后清除初始化标记，再由流程设置维护。勿在 DNS 已切换但上游尚未启动时直接清除。
   - `duxuelai.xyz` 与 `create.duxuelai.xyz` 共用证书，不启用 `www`。2026-12-23 已验证双域 HTTP 挑战目录可达，切换至 webroot，`certbot.timer` 已启用且模拟续签通过。重建时在 API 以管理员身份执行 `certbot reconfigure --cert-name duxuelai.xyz --authenticator webroot --webroot-path /var/www/letsencrypt --preferred-challenges http --deploy-hook 'nginx -t && systemctl reload nginx'`，再用 `certbot renew --cert-name duxuelai.xyz --dry-run --run-deploy-hooks` 验证。云助手默认 60 秒可能不足。
3. **首次拆机是人工前置步骤**：先触发 `Deploy CN maintenance` 输入 `check-cn`，从 `.env.prod.next` 预检三机登录、镜像拉取和 DB/Redis 连接；不切换配置、不停服务、不迁移。Schedule 在 `/var/www/duxue-maintenance/` 下以 `legacy` 单独封住旧 API/Web，`active` 仅控制 Admin。按 §2.4 排空并停止旧服务（含旧 Beat、Web），核对旧 Redis，完成新入口解析与证书准备。流水线不会清空 Redis、改 DNS 或替你停止 Schedule 的旧 API/Worker/Web。公网验收要求 DNS 已指向目标节点。
4. 确认备份与窗口后触发 `Deploy CN maintenance` 输入 `deploy-cn`。准备阶段先拉取镜像、验证 DB/Redis 连通性和三机端点一致性。进入维护后，若任务仍在途或队列非空，脚本中止而不清队列。迁移后逐机实时预检（禁止缓存代替 Admin），核对摘要；Worker ping 只证明控制通道响应，另需人工验证实际消费。
5. **中断恢复**：检查最后执行步骤、各机实际运行镜像与数据库版本。按 §2.4 恢复，必要时在维护状态下单独启动旧 Worker 排空。核验完成后才移除两机的 `active` 文件；残留维护标记会阻止直接重跑。每次发布文件在 `/home/duxue/releases/<SHA>-<run>-<attempt>/`，`current-cn` 是各机启动指针，不是全站验收凭证。中断及重试不得默认回退数据库。

### Guardian Web 正式部署

- 入口为 `https://create.duxuelai.xyz/`，A 记录指向 `duxue-api`（`47.112.196.243`），由 Nginx 终止 TLS（支持 300s 超时、关闭 `proxy_buffering`、最大请求体 `10m`）反代至本机 `127.0.0.1:3031`。
- 深圳统一发布固定 Compose 项目名 `duxue-guardian-web`，不单独回退 Web。
- 单 Web 实例使用命名卷持久化会话，不为首次拆机开发会话迁移逻辑。

### Admin正式站点

- 入口为 `https://admin.duxuelai.xyz/`，运行在 `duxue-schedule`，部署目录 `/home/duxue/duxue-admin`，Nginx 终止 TLS 并**严格拒绝公网 `/api/internal/`**（返回 404）。
- 使用独立管理库 `duxue-admin-prod`；Python 执行器（`executor`）仅在 Docker 内部 `:8011` 提供隔离校验与调试，使用内存 SQLite，不接触业务库。
- `scripts/promote_prod_config.sh` 的 `PROD_ECS_SSH` 指向 Schedule；从 `current-cn` 读取镜像和 Compose，`--wait-deploy` 只等待统一维护工作流。维护中禁止晋升。

### Guardian 双端发码人机验证

- 采用阿里云验证码 2.0（中国内地 Web / App 两个正式场景）；FastAPI 使用仅授予 `yundun-afs:VerifyCaptcha` 权限的专用 RAM AccessKey 验签，验签失败或服务不可用时不发短信/邮件。
- App 默认加载 `https://create.duxuelai.xyz/auth-captcha`（本地调试支持 `adb reverse tcp:3031 tcp:3031`）。

### Guardian APK 与下载页发布

- 公开下载入口：`https://download.duxuelai.xyz/`（托管在阿里云 OSS Bucket `duxue-download-page`，使用仅授予该 Bucket `PutObject`/`GetObject` 的专用 RAM 用户 `duxue-download-publisher`）。
- **官网演示视频**：遵循 **本地预览 → 用户确认 → PR 合入 `main` → 自动发布**，不可变媒体清单归属 `download-page/demo-assets.json`。

#### App 版本管理

- **版本名**以 `duxue-app/pubspec.yaml` 的 `version` 为唯一来源；**构建号**由 `app-release.yml` 的 `GITHUB_RUN_NUMBER` 覆盖；历史版本化 APK 不可覆盖，`index.html` 与 `latest.json` 禁用缓存。

### 本地调试与测试环境约定

| 环境 | PostgreSQL | Redis 逻辑库 | Celery 键与频道前缀 |
|---|---|---|---|
| **生产** | `duxue-prod` | 阿里云 Redis `/0`（专用账号 `duxue_prod`） | `duxue:prod:` |
| **本地调试** | `duxue-test` | 独立测试 Redis `/1`（本机 `16380`，账号 `duxue_test`） | `duxue:test:`（`result_expires=3600`） |

共享实例按项目登记逻辑库编号，无需建库。读学占用 `/0`，云端 `/1` 保留不用；下一个项目可分配 `/2`（生产）、预留 `/3`（测试），使用自己的账号和 `<项目>:<环境>:` 前缀。新增环境先核对实例支持的库数量和已有分配，不复用编号。预留编号不代表允许测试接入生产实例。Redis Pub/Sub 不按逻辑库隔离，频道也要加前缀。

本机安装 `redis-server` 后，在 `duxue-server` 执行 `.venv/bin/python scripts/start_local_redis.py`，重启电脑后再次执行。脚本只监听回环地址，数据保存在 `~/.local/share/duxue/redis-test`，认证成功才更新测试 `.env`。重启本地 API 和 Worker 使配置生效；旧 SSH 隧道中的任务不会自动迁移。各开发机队列独立，不要对共享测试库同时运行多个 Beat。

- `settings.py` 启动时校验上述环境、数据库、Redis 专用账号、非空密码和逻辑库的配对，拒绝 URL 查询参数覆盖选库。
- 直接读写业务键或频道必须使用 `settings.redis_key_prefix`，其他项目使用独立项目名。首次切换前人工核对旧无前缀队列及旧课件状态，发布脚本只检查新生产前缀。
- [阿里云账号权限](https://help.aliyun.com/zh/redis/user-guide/create-and-manage-database-accounts)仅区分只读与读写，[不支持 ACL SETUSER](https://help.aliyun.com/zh/redis/developer-reference/commands-supported-by-apsaradb-for-redis-community-edition)。逻辑库、前缀和 SSH 隧道都不能限制账号访问其他项目的数据。仅同一信任范围内的生产项目可共享实例；测试不得连接生产实例。
