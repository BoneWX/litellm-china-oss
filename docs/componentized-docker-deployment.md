# 组件化 Docker Compose 部署设计

这份文档描述 LiteLLM 在单台 Linux 服务器上的组件化部署目标。生产环境继续使用 Docker Compose，不引入 Kubernetes。生产配置只使用 `green/config.yaml`、`green/models` 和 `ssl`，不再维护蓝绿切换。

生产 Compose 文件位于 [`docker/production/docker-compose.yml`](../docker/production/docker-compose.yml)，部署变量模板位于 [`docker/production/compose.env.example`](../docker/production/compose.env.example)。

## 当前为什么不能直接切换

当前生产环境运行的是单个 LiteLLM 容器。它同时提供模型接口、管理接口、管理页面和后台任务。直接把这个容器替换成 gateway、backend 和 worker 会带来两个问题。

- gateway 和 backend 目前都会导入完整的 `litellm.proxy.proxy_server:app`。路由虽然会在启动后裁剪，完整应用的初始化和内存开销仍然存在。
- 完整应用启动时会注册全部定时任务。gateway、backend 和 worker 同时运行时，系统任务可能重复执行。

新的 Compose 是目标拓扑。启用前必须先完成组件主体拆分和任务所有权改造。

## 目标拓扑

```text
公网
  |
  v
nginx（唯一公开 80/443）
  |
  +-- gateway -> ocr-adapter
  |      |
  |      `-> PostgreSQL
  |
  +-- backend -> PostgreSQL
  |
  `-- ui

worker ------> PostgreSQL
migrations --> PostgreSQL
prometheus --> gateway / backend
```

gateway、backend、worker 使用同一份 LiteLLM 核心代码和同一个数据库。它们通过进程角色和依赖范围区分，不拆成互相同步调用的网络微服务。

当前不引入 Redis。初期 worker 只有一个副本，集群任务由它独占执行。只有 gateway 需要多个独立进程并共享限流、预算和任务锁时，再增加 Redis。

## 容器职责

| 服务 | 职责 | 对外端口 |
|---|---|---|
| `nginx` | HTTPS、静态公开文件和组件路由 | 80、443 |
| `gateway` | 模型请求、认证、限流、路由、成本与消费事件 | 无 |
| `backend` | 管理 API、配置、用户、预算和报表查询 | 无 |
| `ui` | 管理页面静态资源 | 无 |
| `worker` | 预算重置、清理归档、报表和密钥轮换 | 无 |
| `migrations` | 数据库结构迁移，执行后退出 | 无 |
| `ocr-adapter` | OCR 处理 | 无 |
| `postgres` | 业务数据库 | 无 |
| `prometheus` | 内部指标采集 | 宿主机回环地址 |

gateway 和 backend 同时加入 `edge` 与 `internal` 两个 Docker 网络。nginx 和 ui 只能访问 `edge`。worker、migrations、ocr-adapter、postgres 和 prometheus 只能访问 `internal`。PostgreSQL、OCR、gateway 和 backend 不再把端口发布到宿主机。

## 配置与密钥

生产配置统一放在：

```text
/opt/litellm/litellm-offline/
  green/
    config.yaml
    models/
  custom_callbacks.py
  ssl/
  production/
    env/
      gateway.env
      backend.env
      worker.env
      migrations.env
    secrets/
      postgres_password
    nginx/
      componentized.conf
    prometheus.yml
```

`green/config.yaml`、`green/models`、证书和自定义回调均只读挂载。gateway、backend 和 worker 不修改配置文件，配置变更通过管理 API 写入数据库。

环境文件按权限拆分，不能把当前所有变量复制给每个容器。

- `gateway.env` 包含数据库、主密钥、LiteLLM 加密盐、模型供应商密钥和 OCR 配置。
- `backend.env` 包含数据库、主密钥、LiteLLM 加密盐、管理认证和邮件配置。
- `worker.env` 包含数据库、主密钥、邮件、账单和备份目录相关配置。
- `migrations.env` 只包含数据库连接。
- `postgres_password` 只保存 PostgreSQL 容器初始化所需的数据库密码。文件中不要包含结尾说明文字。

这些文件只保存在服务器，权限设置为仅部署用户可读。真实的 `.env`、数据库密码、模型 API Key 和证书私钥不能提交到仓库。

## 镜像与构建

目标发布需要五个本地镜像：

```text
litellm-gateway:<version>
litellm-backend:<version>
litellm-worker:<version>
litellm-migrations:<version>
litellm-ui:<version>
```

同一次发布中的 LiteLLM 镜像使用相同版本标签。gateway、backend 和 worker 在构建时共享 Python 依赖、Rust 扩展和 Prisma 产物，再生成不同运行目标。migrations 使用独立的轻量依赖链。

现有 `nginx-litellm`、`postgres-litellm`、`prometheus-litellm` 和 `ocr-adapter` 镜像继续使用。Compose 默认 `pull_policy` 为 `never`，发布前必须显式构建或导入对应版本的镜像。

## 路由配置与指标配置

现有 Nginx `default.conf` 把所有请求转发给单一 `litellm` 容器，不能直接用于组件拓扑。组件路由配置必须等代码中的路由归属完成后再生成，当前不通过路径前缀猜测 gateway 和 backend 的边界。

路由归属完成后，Nginx 至少需要把以下请求分开处理：

- 模型、Embedding、图片、语音、Responses、MCP、实时通信和供应商转发进入 gateway。
- 管理 API 进入 backend。
- `/ui`、构建资源和前端运行时配置进入 ui。
- `/codex/models.json`、`/scripts` 等公开静态内容继续由 nginx 提供。

Prometheus 也需要把抓取目标从 `litellm:4000` 改为实际组件地址。指标抓取路径和鉴权方式在 gateway 与 backend 的指标端点确定后再更新。

## 启用前提

在切换生产流量前，需要逐项满足下面的条件。

1. gateway、backend 和 worker 分别拥有明确的组件身份和启动入口。
2. gateway 只运行请求相关和本进程需要的后台工作。
3. backend 不启动集群定时任务。
4. worker 独占集群级定时任务，并且初期只有一个副本。
5. gateway worker 心跳带有组件标签，统计时不会被 backend 或 worker 污染。
6. gateway 和 backend 按组件注册路由，不再先启动完整应用再裁剪路由。
7. 数据库结构更新由 migrations 镜像执行，gateway、backend 和 worker 不在启动时执行 DDL。
8. componentized Nginx 配置通过路由测试，未知路径默认拒绝。
9. 组件镜像在同一服务器上通过无外网、非 root 启动测试。
10. 记录当前内存和请求峰值，再确认 Compose 中的资源上限。

任何一个条件未满足时，继续运行当前单体 Compose。新的 Compose 文件不能作为只替换镜像名称的部署步骤。

## 数据保留

Compose 显式引用现有外部卷：

```text
litellm_postgres_data
litellm-offline_prometheus_data
```

这两个卷不会由新项目重新创建。停止旧项目不会删除已有数据。切换前仍需先完成 PostgreSQL 备份，并验证备份可以恢复。不要使用 `docker compose down -v`。

## 迁移步骤

代码前提满足并准备好四个环境文件、PostgreSQL 密码文件、Nginx 配置和 Prometheus 配置后，按以下顺序执行。下面的命令只描述目标流程，不会由本仓库自动运行。

1. 构建或导入同版本的五个组件镜像。
2. 备份 PostgreSQL，并验证现有两个数据卷的名称。
3. 配置 `docker/production/compose.env`，不要把该文件提交到仓库。
4. 停止旧 Compose 项目。此时 Nginx 会短暂不可用。
5. 使用新配置检查渲染结果。
6. 只启动 PostgreSQL，确认它连接到现有数据卷。
7. 单独执行数据库 migration Job。
8. 启动 gateway、worker 和 OCR 服务。
9. 检查 gateway 健康状态、OCR 健康状态和 worker 日志。
10. 启动 backend、ui 和 nginx。
11. 验证模型请求、管理 API、管理页面、静态文件和指标。

Compose 渲染检查不解析真实环境文件：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  config --no-env-resolution --no-interpolate -q
```

数据库迁移必须显式执行：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  --profile migration run --rm migrations
```

常驻组件启动：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  up -d postgres gateway worker backend ui nginx ocr-adapter prometheus
```

## 发布与回退

初期每次发布使用同一提交生成全部 LiteLLM 组件镜像，并作为一个批次升级。独立升级 gateway 或 backend 只有在其 API 兼容范围明确后再启用。

升级顺序保持为：备份数据库，构建新版本镜像，执行兼容旧版本的数据库迁移，替换 worker 和 gateway，替换 backend 和 ui，最后验证并清理旧镜像。

回退应用时使用上一组同版本组件镜像。数据库迁移遵循先扩展、后切换、最后清理的顺序，不能在旧版本仍可能回退时立即删除字段或表。

单机 Compose 不提供 Kubernetes 式滚动发布。第一阶段接受短暂停机，优先保证自动重启、端口收敛、资源隔离、数据库备份和明确的任务所有者。
