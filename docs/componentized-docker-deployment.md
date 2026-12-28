# 单机 LiteLLM 分体部署

生产环境使用单台 Linux 服务器上的 Docker Compose，不引入 Kubernetes。部署只读取 `green/config.yaml` 和 `green/models`，不再维护蓝绿切换。

当前只拆出三类独立产物。

| 产物 | 运行方式 | 职责 |
|---|---|---|
| `litellm-runtime` | 一个长期运行的容器 | 模型接口、管理 API、唯一的后台调度器 |
| `litellm-ui` | 一个长期运行的容器 | 管理页面静态资源 |
| `litellm-migrations` | 每次升级时运行一次 | 数据库结构迁移和必要的一次性修复 |

nginx、OCR adapter、PostgreSQL、Prometheus 继续作为基础设施容器。Prometheus 使用同一个 `litellm-runtime` 镜像启动 metrics 附属容器，不增加新的应用镜像类型。

metrics 共享目录由同镜像的一次性初始化容器设置权限。该容器只执行目录所有者调整，完成后退出。

生产 Compose 位于 [`docker/production/docker-compose.yml`](../docker/production/docker-compose.yml)，变量模板位于 [`docker/production/compose.env.example`](../docker/production/compose.env.example)。

## 拓扑

```text
公网
  |
  v
nginx（唯一公开 80/443）
  |
  +-- /ui、前端资源 -> ui
  |
  `-- 模型、管理 API、MCP、供应商接口 -> litellm
                                           |
                                           +-> ocr-adapter
                                           +-> PostgreSQL

metrics（与 litellm 共用镜像和指标目录）
  |
  `-> prometheus

migrations（一次性任务） -> PostgreSQL
```

gateway、backend 和 worker 暂不成为独立生产容器。当前服务器只有四个 CPU、约 15 GiB 内存，LiteLLM 单进程负载较低，拆分更多完整应用进程会增加内存和调度器重复执行风险。代码内部可以继续建立模块和任务边界，待实际出现扩容、后台任务干扰或独立发布需求后再拆进程。

`litellm-runtime` 只能运行一个副本和一个应用进程。它目前承载完整应用生命周期和后台调度器，增加副本或 Uvicorn worker 前必须先完成任务所有权、分布式锁和组件身份改造。

## 为什么采用这三个产物

UI 只需要 nginx 和静态文件。把它放进 runtime 镜像会让每次前端调整都进入完整的 Python、Rust 和 Prisma 构建流程，也会让后端镜像携带不需要的页面文件。

数据库迁移是一次性操作。把它放进常驻服务会在每次启动时执行迁移判断，并要求运行镜像携带完整迁移启动流程。独立 migrations 镜像可以让运行服务只连接已经迁移完成的数据库。

runtime 保留完整 LiteLLM 能力，包括模型请求、管理 API、SAML、Admin MCP、Bedrock realtime 和当前后台任务。它与现有单体功能保持一致，不改变线上请求路径。

## 镜像

### Runtime

构建完整运行镜像：

```bash
docker build \
  -f runtime/Dockerfile \
  -t "litellm-runtime:${RELEASE_TAG}" \
  .
```

`runtime/Dockerfile` 使用 Uvicorn 直接启动 `litellm.proxy.proxy_server:app`。它不经过会自动执行数据库迁移的 `litellm` CLI。

runtime 镜像保留 Python Prisma 查询引擎和生成的客户端，但不安装 Node 运行时，也不复制 Next.js 页面产物。镜像默认设置 `DISABLE_SCHEMA_UPDATE=true` 和 `LITELLM_UI_ENABLED=false`。配置文件通过 `CONFIG_FILE_PATH=/app/config.yaml` 加载。

### UI

构建独立管理页面：

```bash
docker build \
  -f ui/Dockerfile \
  -t "litellm-ui:${RELEASE_TAG}" \
  .
```

UI 容器以 nginx 提供静态页面，并读取 `LITELLM_BACKEND_URL` 生成前端运行时配置。该地址应该是浏览器可访问的公开来源地址。

### Migrations

构建一次性迁移镜像：

```bash
docker build \
  -f migrations/Dockerfile \
  -t "litellm-migrations:${RELEASE_TAG}" \
  .
```

迁移镜像只通过 Compose 的 `migration` profile 显式运行，不随普通 `docker compose up` 启动。

同一次发布中的三个 LiteLLM 镜像使用相同版本标签。nginx、PostgreSQL、Prometheus 和 OCR 继续使用现有本地镜像。

## 配置与密钥

生产文件统一放在：

```text
/opt/litellm/litellm-offline/
  green/
    config.yaml
    models/
  custom_callbacks.py
  ssl/
  production/
    env/
      runtime.env
      migrations.env
    secrets/
      postgres_password
    nginx/
      componentized.conf
    prometheus.yml
```

`green/config.yaml`、`green/models` 和 `custom_callbacks.py` 以只读方式挂载到 runtime。备份目录保持可写，因为当前清理和归档任务仍在唯一 runtime 进程内执行。

`runtime.env` 包含数据库连接、主密钥、模型供应商、OCR、邮件和账单相关变量。`migrations.env` 只需要数据库连接。PostgreSQL 密码放在单独文件中，并通过 Docker secret 提供。

仓库中的环境文件只包含变量名称和占位值。服务器上的真实文件权限应限制为部署用户可读，不能提交到 Git。

## Nginx

`docker/production/nginx/componentized.conf.example` 提供了目标配置模板。

- `/ui` 和前端静态资源进入 UI 容器。
- 模型接口、管理 API、MCP 和供应商转发进入 runtime 容器。
- `/scripts` 与 `/codex/models.json` 继续由 nginx 直接提供。
- 80 和 443 是唯一公开端口。

部署时需要把示例中的域名和证书文件名替换为生产值，并保存为：

```text
/opt/litellm/litellm-offline/production/nginx/componentized.conf
```

## 指标

`docker/production/prometheus.yml.example` 中的抓取目标是 `metrics:4001`。runtime 和 metrics 共享 `PROMETHEUS_MULTIPROC_DIR`，metrics 容器提供无需虚拟 Key 的内部 `/metrics`。

部署时需要把示例保存为：

```text
/opt/litellm/litellm-offline/production/prometheus.yml
```

Prometheus 只绑定宿主机回环地址，不直接暴露到公网。

## 数据卷

Compose 显式引用既有外部卷：

```text
litellm_postgres_data
litellm-offline_prometheus_data
```

新项目不会创建新的数据库卷。切换前仍需要完成 PostgreSQL 备份并验证恢复。不要执行 `docker compose down -v`。

## 启用前提

满足以下条件后才可以切换生产流量。

1. 三个组件镜像使用同一版本号完成构建。
2. `runtime.env`、`migrations.env` 和 `postgres_password` 已按实际变量拆分。
3. `green/config.yaml`、`green/models` 和回调文件检查通过。
4. Nginx 目标配置已替换域名和证书路径，并通过 `nginx -t`。
5. Prometheus 目标配置指向 `metrics:4001`。
6. 已备份 PostgreSQL 并确认两个外部卷存在。
7. 确认旧 Compose 项目和应用容器已经停止，避免端口和数据连接冲突。

## 切换步骤

1. 构建同版本的 runtime、UI 和 migrations 镜像。
2. 备份 PostgreSQL。
3. 准备 `/opt/litellm/litellm-offline/production` 下的环境文件、密钥、Nginx 配置和 Prometheus 配置。
4. 停止旧 Compose 项目。
5. 检查 Compose 渲染结果。
6. 启动 PostgreSQL 并确认它使用现有数据卷。
7. 单独执行 migrations。
8. 启动 runtime、UI、OCR、metrics、nginx 和 Prometheus。
9. 检查模型请求、管理 API、管理页面、指标和后台任务日志。

Compose 配置检查：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  config --no-env-resolution --no-interpolate -q
```

执行迁移：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  --profile migration run --rm migrations
```

启动常驻组件：

```bash
docker compose \
  --env-file docker/production/compose.env \
  -f docker/production/docker-compose.yml \
  up -d postgres ocr-adapter litellm metrics ui nginx prometheus
```

## 发布与回退

每次升级先执行兼容旧版本的数据库迁移，再替换 runtime 和 UI。runtime 必须保持单副本；不能通过增加 runtime 容器绕过当前调度器边界。

回退应用时使用上一组同版本 runtime、UI 和 migrations 镜像。数据库迁移采用先扩展、后切换、最后清理的方式，在旧版本仍可能需要回退时不能立即删除字段或表。

第一阶段接受短暂停机。优先保证端口收敛、自动重启、资源限制、配置只读、备份恢复和明确的数据卷，不引入 Kubernetes 或多主机编排。
