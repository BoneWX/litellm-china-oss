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

生产 Compose 位于 [`docker/production/docker-compose.yml`](../docker/production/docker-compose.yml)，固定部署变量模板位于 [`docker/production/compose.env.example`](../docker/production/compose.env.example)，当前生效镜像标签单独保存在 [`release.env.example`](../docker/production/release.env.example)。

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

## 发布方式

GitHub 只用于同步源码，不承担生产镜像构建、生产验证或生产部署。该项目不使用 GitHub Actions、Jenkins、自托管 Runner 或外部 Registry 作为生产发布链路。

正式镜像在个人 Windows 主机上构建，然后通过办公网络传到 `litellm-ai`：

```text
Windows 本地源码
  -> scripts/release.ps1
  -> runtime / UI / migrations 镜像
  -> 镜像归档、SHA256、release.json、部署包
  -> 办公网络 SCP
  -> deploy-production.sh
  -> litellm-ai
```

在 Windows 仓库根目录执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1 -Upload
```

上传成功后，脚本会输出可以直接复制执行的 `Prepare` 和 `Deploy` 命令。远端波浪号保持未加引号，由目标机器的 Bash 展开。

Windows 自带的 PowerShell 5.1 使用 `powershell.exe`。命令中的 `pwsh` 只适用于另行安装的 PowerShell 7。

脚本自动读取 `pyproject.toml` 中的版本，生成类似 `v1.109.0-20261228143000-0fb3e4bb` 的固定版本。也可以显式传入 `-Version`。

发布脚本会拒绝包含未提交修改的工作区，并列出当前改动以及 `git status`、`git diff`、`git add`、`git commit` 和 `git stash` 命令，由操作者决定提交、暂存或完成合并。`-AllowDirty` 只用于本地测试构建，并且不能和 `-Upload` 同时使用。测试构建会附加 `-dirty-<时间>` 标签，防止被误认为正式版本。

## 镜像

`runtime/Dockerfile` 生成完整 LiteLLM 应用，使用 Uvicorn 直接启动 `litellm.proxy.proxy_server:app`。它不经过会自动执行数据库迁移的 `litellm` CLI，默认设置 `DISABLE_SCHEMA_UPDATE=true` 和 `LITELLM_UI_ENABLED=false`。

runtime 镜像保留 Python Prisma 查询引擎、Rust 扩展、管理 API 和模型接口，但不安装 Node 运行时，也不复制 Next.js 页面产物。配置文件通过 `CONFIG_FILE_PATH=/app/config.yaml` 加载。

生产 runtime 和 migrations 构建固定为 `linux/amd64`。`uv` 基础镜像使用当前办公网络可访问的华为云 SWR 镜像，并通过清单摘要锁定版本。

`ui/Dockerfile` 生成独立管理页面。UI 容器以 nginx 提供静态页面。UI 与 LiteLLM API 由同一个 nginx 入口提供时，页面默认使用当前访问地址作为同源后端，因此通过域名或 IP 访问都不需要写入固定来源地址。只有 UI 与 API 确实位于不同来源时，才在 `compose.env` 中设置 `LITELLM_UI_BACKEND_URL`；该值必须能从用户浏览器访问，并且协议与证书有效。

UI 的 Node 和 nginx 基础镜像使用当前办公网络可访问的华为云 SWR 路径，并通过各自 `linux/amd64` 清单摘要锁定版本。

`migrations/Dockerfile` 生成一次性迁移镜像。迁移只通过 Compose 的 `migration` profile 显式运行，不随普通 `docker compose up` 启动。

同一次发布中的三个 LiteLLM 镜像使用相同版本标签。nginx、PostgreSQL、Prometheus 和 OCR 继续使用现有本地镜像。

## 发布包

`scripts/release.ps1` 为每个版本生成独立目录：

```text
dist/releases/<version>/
  litellm-images-<version>.tar
  litellm-images-<version>.tar.sha256
  release.json
  deployment/
    docker-compose.yml
    deploy-production.sh
    first-cutover-production.sh
    prepare-production-host.sh
    production-host-checks.py
    render-production-config.py
    compose.env.example
    release.env.example
    nginx/componentized.conf.example
    prometheus.yml.example
```

`release.json` 记录 Git 提交、构建时间、平台、三个镜像标签和镜像 ID。镜像归档只包含程序与运行环境，不包含 `.env`、数据库密码、模型 API Key 或证书私钥。

## 主机准备与预检

发布包内提供 `prepare-production-host.sh`，用于在首次切换或升级前一次完成可自动化的主机准备，并检查仍需要人工处理的项。脚本是幂等的，不会覆盖已经存在的环境文件、证书配置或密钥。

```bash
bash /home/ai-litellm/litellm-releases/<version>/deployment/prepare-production-host.sh \
  <version>
```

默认执行会创建权限为 `700` 的 `~/litellm-production`、日志备份状态、环境、Nginx 和密钥目录。缺失的 `compose.env`、`nginx/componentized.conf` 和 `prometheus.yml` 会从发布包模板生成，并从只读 `green/config.yaml` 渲染生产配置。已有文件保持原样。

首次从旧单体 Compose 切换时，可以让脚本从旧 LiteLLM 容器导入环境变量，避免手工拆分 `runtime.env` 和 `migrations.env` 时漏项：

```bash
bash /home/ai-litellm/litellm-releases/<version>/deployment/prepare-production-host.sh \
  <version> --legacy-container litellm-offline-litellm-1
```

导入只写入尚不存在的文件，不打印变量值，也不会覆盖已有文件。脚本会保存容器中的安全环境变量，从 `DATABASE_URL` 生成 `migrations.env` 和 PostgreSQL 密码文件。包含特殊字符而无法可靠写入 Compose 环境文件的变量会列出变量名，由操作者人工迁移。

内网旧主机使用根目录 `config.yaml` 和内联模型列表，没有 `green` 目录。它使用独立旧 Nginx 配置保留现有域名、证书、MCP 和 `/codex-deploy` 文件，同时把静态文件路径和空模型目录作为 Compose 挂载参数传入。准备命令需要显式启用内网模式：

```bash
bash /home/ai-litellm/litellm-releases/<version>/deployment/prepare-production-host.sh \
  <version> --internal --legacy-container litellm-offline-litellm-1
```

内网模式会从旧容器导入环境，把 `DATABASE_URL` 的主机名从 `db` 改写为 `postgres`，保留用户名、密码、端口、数据库名和查询参数。它从旧 Nginx 配置生成生产状态目录中的副本，不修改 `/opt/litellm/litellm-offline`，并逐项比较旧 runtime 环境与解析后的 Compose 有效环境，防止 Compose 空默认值覆盖 OCR 等行为参数。

准备脚本会把实际配置源写入 `compose.env` 的 `LITELLM_DEPLOY_CONFIG_SOURCE`。每次部署由该路径重新生成可信代理配置，外网默认使用 `green/config.yaml`，内网使用旧目录根下的 `config.yaml`。重复准备只更新部署路径和缺失键，保留已有密钥、资源限制和其他自定义变量。

内网首次准备前，需要由 root 创建部署备份目录并交给部署用户：

```bash
sudo install -d -o ai-litellm -g ai-litellm -m 0700 /data/litellm-production
```

脚本随后检查以下前提：

- 发布包、SHA256 和 `release.json`
- Docker 守护进程、`linux/amd64` 架构和 Compose v2
- `litellm_postgres_data`、`litellm-offline_prometheus_data` 两个外部卷
- nginx、PostgreSQL、Prometheus 和 OCR 的本地基础镜像
- 渲染后的 Compose、固定网络子网和端口占用
- `green` 配置引用的环境变量是否都由 `runtime.env` 或 `compose.env` 提供
- `runtime.env`、`migrations.env` 与 PostgreSQL 密码的一致性
- Nginx 上游、证书文件和 Prometheus `metrics:4001`
- `/opt/litellm/backups` 的完整 runtime UID、共享组、setgid、目录和文件权限
- 内网模式下 Docker 和 containerd 数据根均位于 `/data`
- 内网数据库升级备份目录位于 `/data`
- 旧 `litellm-offline` 项目和当前 `litellm-components` 项目的运行状态

只检查、不创建目录和模板时添加 `--check`。脚本发现阻塞项时返回非零，并在修正后可以直接重复执行。通过后会输出下一次部署命令。首次切换时，仍需先停止整个旧 Compose 项目，不能只停止入口代理，否则旧数据库可能与新 PostgreSQL 同时打开同一数据卷。

## 独立数据盘的容器存储迁移

当主机把独立大容量卷挂载到 `/data` 时，Docker 和 containerd 的数据根目录都应迁到该卷，避免镜像层、容器日志和数据库卷继续增长在系统盘。迁移必须同时覆盖 `/var/lib/docker` 和 `/var/lib/containerd`，不能只修改 Docker 的 `data-root`。

仓库提供默认只预检的迁移脚本：

```bash
sudo bash scripts/migrate-container-storage-to-data.sh --data-root /data
```

预检会确认 `/data` 是独立文件系统、空间满足完整复制要求、目标目录为空，并报告迁移源和目标。它不会停止服务或修改配置。进入维护窗口后，只有显式执行以下命令才会停止 Docker、Docker socket 和 containerd，复制并校验两个数据根，切换配置，再验证镜像、卷、容器和旧 LiteLLM 健康状态：

```bash
sudo bash scripts/migrate-container-storage-to-data.sh --data-root /data --execute
```

迁移脚本在 `/data` 保存配置备份。原 `/var/lib/docker` 和 `/var/lib/containerd` 保持不动，作为回滚副本，稳定观察期内不能删除。只有确认迁移后的旧栈、数据库卷和新分体栈都正常，并经过单独确认后，才清理根盘上的原副本释放空间。

内网切换分体架构前还应把数据库升级前备份目录显式放到 `/data` 下，不依赖用户主目录所在的系统盘。归档同步仍继续使用既有 `/opt/litellm/backups`，不能因为迁移容器数据根而改变数据库归档和 NAS 同步路径。

内网首次切换使用发布包内的 `first-cutover-production.sh`。脚本会记录并停止 `litellm-offline` 项目的全部运行容器，然后调用普通部署脚本。新栈失败时，它删除未完成的新项目容器但不删除卷，并重新启动原容器：

```bash
bash /home/ai-litellm/litellm-releases/<version>/deployment/first-cutover-production.sh \
  <version> --legacy-project litellm-offline
```

该脚本只用于首次切换。后续升级继续使用 `deploy-production.sh`。

打内网发布包时显式指定 SSH 目标，避免把面向内网准备的包上传到别的主机：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1 -TargetHost inlitellm-ai -Upload
```

## 配置与密钥

`/opt/litellm/litellm-offline` 由 root 管理，部署用户只读使用：

```text
/opt/litellm/litellm-offline/
  green/
    config.yaml
    models/
  custom_callbacks.py
  ssl/
  srv/scripts/
```

部署用户 `ai-litellm` 主目录保存可写部署状态：

```text
/home/ai-litellm/
  litellm-releases/
    <version>/
  litellm-production/
    config.yaml
    compose.env
    release.env
    env/
      runtime.env
      migrations.env
    secrets/
      postgres_password
    nginx/
      componentized.conf
    prometheus.yml
    backups/
```

`green/config.yaml`、`green/models`、证书和公开脚本继续从只读的 `/opt/litellm/litellm-offline` 挂载。部署用户不需要 `/opt` 的写权限。

每次部署会从 `green/config.yaml` 生成 `~/litellm-production/config.yaml`。生成时加入 `use_x_forwarded_for: true`、固定 edge 子网作为可信代理范围、一跳代理计数以及登录限流使用的可信代理范围。生成文件再以只读方式挂载到 runtime。这样 green 仍是配置源，同时不会修改正在运行的旧配置文件。

生产 Compose 固定网络子网为 `172.30.250.0/24` 和 `172.30.251.0/24`，分别用于 nginx 代理入口和内部服务。可信代理范围只包含 edge 子网。客户端伪造的 X-Forwarded-For 左侧地址不会用于 MCP 或登录来源判断。

宿主 `/opt/litellm/backups` 仍然原样映射到 runtime 内的 `/opt/litellm/backups`。这不是可以迁到主目录的普通状态目录，主机上的 `nas-sync.service` 会持续把 `/opt/litellm/backups/cleanup` 同步到 NAS。runtime 固定使用 `umask 0002`，新归档保留共享组写权限。

当前主机上的 `nas-sync.service` 每月 1 日 03:00（`Asia/Shanghai`）按开始月份把一级日期目录打包为月度 `tar.gz`，再以 `append_only` 模式同步到 `/mnt/nas-log-archive/litellm/exNet`。本地归档只有在远端 SHA256 校验成功后才从 `/var/lib/nas-sync/archive` 删除。`delete_source_after_archive` 会在源目录成功打包后删除 `/opt/litellm/backups/cleanup` 中的日期目录，因此源目录为空属于正常完成状态。失败时本地归档用于重试，不能手工删除或绕过校验。

切换前需要由 root 修正共享目录权限，移除当前失效的扩展 ACL，并让 runtime UID `65532` 与 `nas-sync` 组共同拥有目录：

```bash
sudo setfacl -R -b /opt/litellm/backups
sudo chown -R 65532:nas-sync /opt/litellm/backups
sudo find /opt/litellm/backups -type d -exec chmod 2770 {} +
sudo find /opt/litellm/backups -type f -exec chmod 0660 {} +
```

目录的 setgid 位保证 runtime 后续创建的目录继续属于 `nas-sync` 组。`~/litellm-production/backups` 只保存部署脚本创建的 PostgreSQL 升级前备份，部署脚本设置 `umask 077`，备份及其 SHA256 文件权限固定为 `600`，与日志归档目录分离。

`runtime.env` 包含数据库连接、主密钥、模型供应商、OCR、邮件和账单相关变量。`migrations.env` 只需要数据库连接。PostgreSQL 密码放在单独文件中，并通过 Docker secret 提供。

`runtime.env` 是 runtime 应用配置的唯一来源。`litellm` 服务通过 `env_file` 加载它，不应在 `environment` 中重复声明 `ENABLE_OCR_ADAPTER` 或 `OCR_*`。Compose 插值不会读取服务级 `env_file`，重复声明会用空值或默认值覆盖 `runtime.env`。

`compose.env` 保存数据库名称、资源限制、路径和端口等稳定配置。`release.env` 只保存当前生效的三个镜像标签，由部署脚本在健康检查成功后原子替换。发布失败时保留旧文件，避免服务器重启后误用未验证镜像。

仓库中的环境文件只包含变量名称和占位值。服务器上的真实文件权限应限制为部署用户可读，不能提交到 Git。

## Nginx

`docker/production/nginx/componentized.conf.example` 提供了目标配置模板。

- `/ui` 和前端静态资源进入 UI 容器。
- 模型接口、管理 API、MCP 和供应商转发进入 runtime 容器。
- `/scripts` 与 `/codex/models.json` 继续由 nginx 直接提供。
- 80 和 443 是唯一公开端口。

部署时需要把示例中的域名和证书文件名替换为生产值，并保存为：

```text
/home/ai-litellm/litellm-production/nginx/componentized.conf
```

## 指标

`docker/production/prometheus.yml.example` 中的抓取目标是 `metrics:4001`。runtime 和 metrics 共享 `PROMETHEUS_MULTIPROC_DIR`，metrics 容器提供无需虚拟 Key 的内部 `/metrics`。

runtime、metrics 和 migrations 均设置 `LITELLM_LOCAL_MODEL_COST_MAP=true`，使用镜像内置价格表，避免生产启动依赖 GitHub 网络。

部署时需要把示例保存为：

```text
/home/ai-litellm/litellm-production/prometheus.yml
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

1. Windows 已通过 `scripts/release.ps1` 构建并上传同版本发布包。
2. `prepare-production-host.sh <version>` 已通过全部预检。
3. `runtime.env`、`migrations.env` 和 `postgres_password` 已按实际变量拆分。
4. `compose.env` 已按生产路径、端口和资源限制填写。
5. `green/config.yaml`、`green/models` 和回调文件检查通过。
6. Nginx 目标配置已替换域名和证书路径。
7. Prometheus 目标配置指向 `metrics:4001`。
8. 已确认两个现有外部卷存在。
9. 首次从旧单体项目切换时，先停止旧 Compose 项目，避免端口和数据连接冲突。

## 切换步骤

首次安装时，Windows 执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1 -Version v1.109.0-20261228-initial -Upload
```

在服务器执行对应发布包中的部署脚本：

```bash
bash /home/ai-litellm/litellm-releases/v1.109.0-20261228-initial/deployment/prepare-production-host.sh \
  v1.109.0-20261228-initial

bash /home/ai-litellm/litellm-releases/v1.109.0-20261228-initial/deployment/deploy-production.sh \
  v1.109.0-20261228-initial
```

部署脚本按以下顺序执行：

1. 校验镜像归档 SHA256。
2. 导入三个镜像并检查标签。
3. 从 green 配置生成带可信代理设置的生产配置。
4. 生成临时 `release.env`。
5. 检查 Compose 配置。
6. 启动 PostgreSQL。
7. 只读检查新迁移镜像是否存在尚未执行的 Prisma 迁移。
8. 首次分体部署，或存在待执行迁移、无法确认迁移状态时，完整备份数据库。Windows 开发机上的外网主机使用用户主目录下的备份目录，内网主机使用 `/data/litellm-production/backups`。
9. 在旧应用仍运行的情况下执行兼容数据库迁移和数据库维护。
10. 使用新版本启动全部服务并等待健康检查。
11. 验证 Nginx 到 runtime、UI 和内部 metrics 的请求。
12. 健康检查通过后，原子更新 `/home/ai-litellm/litellm-production/release.env`。

日常升级时旧应用在迁移期间继续运行。新版本启动失败时，脚本使用上一份 `release.env` 重新启动旧版本。内网首次切换由 `first-cutover-production.sh` 在部署前停止全部旧容器，并在失败时恢复原容器。迁移必须遵循先扩展、后切换、最后清理的兼容原则。

## 发布与回退

日常升级只需在 Windows 执行 `scripts/release.ps1 -Upload`，然后在服务器运行新发布包中的部署脚本。runtime 必须保持单副本，不能通过增加 runtime 容器绕过当前调度器边界。

应用回退使用保留在服务器上的历史发布包：

```bash
bash /home/ai-litellm/litellm-releases/<previous-version>/deployment/deploy-production.sh \
  <previous-version> --rollback
```

回退模式仍然校验并导入镜像，但跳过数据库迁移和完整数据库备份。数据库迁移采用先扩展、后切换、最后清理的方式，在旧版本仍可能需要回退时不能立即删除字段或表。

第一阶段接受短暂停机。优先保证端口收敛、自动重启、资源限制、配置只读、备份恢复和明确的数据卷，不引入 Kubernetes 或多主机编排。
