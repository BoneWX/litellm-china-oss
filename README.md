# LiteLLM China OSS

> 面向中国业务场景的 LiteLLM 社区衍生项目
>
> **本项目为非官方分支，与 Berri AI 和 LiteLLM 官方团队没有隶属、授权或背书关系。**

本项目基于 [BerriAI/litellm](https://github.com/BerriAI/litellm) 开发，当前版本为 `1.109.0`。定制方向包括中国法定节假日错峰计费、完整简体中文管理后台、人民币金额展示、OSS-only 构建以及预算计数正确性修复。

项目地址：[BoneWX/litellm-china-oss](https://github.com/BoneWX/litellm-china-oss)

## 当前版本

当前验证版本包含以下主要改动：

| 日期 | 模块 | 更新内容 |
| --- | --- | --- |
| 2026-12-23 | DeepSeek Responses | 增加按部署开启的原生 Responses API 透传，保留消息 phase 与 DeepSeek 原生事件，未开启的部署继续使用 Chat Completions 桥接 |
| 2026-12-17 | 成本优化 | 完成成本优化页面及共享节省图表、日期选择器的简体中文覆盖，技术名称保持原文，英文继续作为默认和回退语言 |
| 2026-12-15 | 代码审计 | 为风险发现保留精确的消息内容块、字符偏移、行列号、命中次数和脱敏片段，便于复核与定位原始请求 |
| 2026-12-15 | 策略关联 | 移除策略关联页的企业版功能提示及相关中英文文案，策略关联继续作为开源能力开放 |
| 2026-12-14 | 护栏 / 管理后台 | 移除第三方合作护栏和 Decision Model 护栏入口，保留 LiteLLM Content Filter、LLM-as-a-Judge、通用护栏 API、MCP 安全和工具权限等内置能力；Content Filter 使用“中文（English）”显示名称，新建实例默认使用英文短标识 |
| 2026-12-14 | 用量导出 / 官方账单 | 支持同时上传 DeepSeek CSV 和智谱 XLSX，生成一份官方账单对齐的合并 XLSX；模型映射从 Router 自动读取，零网关费用时按 Token 或请求数分摊 |
| 2026-12-03 | 日志清理 / 归档 | 增加可配置清理计划、删除前 CSV.GZIP 归档、代码审计归档、后台立即执行，以及按实际数据日期范围生成的扁平归档目录 |
| 2026-11-27 | 管理后台 / 开发工具 | 移除“学习资源”外部链接入口及其中英文文案、页面元数据；该功能没有对应的后端 API |
| 2026-11-27 | 管理后台 / 模型分析 | 移除 Beta“模型排行榜”入口、独立页面、`GET /model-insights` 和 `GET /model-insights/tasks`；用量页模型统计与每日模型用量汇总保持不变 |
| 2026-11-27 | 管理后台 / 智能体 | 移除 Beta“Lens”入口、独立页面、管理端代理、追踪读写 API、OTLP 发送和 Helm/Docker 连接配置 |
| 2026-11-27 | 管理后台 / UI API | 移除通知铃铛、Auto Router 公告和 `GET /get/latest_release_info` 在线版本检查 |
| 2026-11-27 | 管理后台 / 公开 API | 移除 LiteLLM Blog 动态入口、首页动态、`GET /public/litellm_blog_posts`，并停止访问外部 RSS |
| 2026-11-27 | 管理后台 / UI API | 移除工作区菜单中的 Moyai 入口、独立连接页及 `/moyai/connect/*` 快速连接接口 |
| 2026-11-27 | 聊天工作区 | 完成独立 Chat 页面的简体中文覆盖，包括对话、模型、MCP 集成、凭据、API Key、日志和用量 |
| 2026-11-17 | 管理后台 | 完成主要页面和复杂交互页面的简体中文覆盖 |
| 2026-11-17 | 前端构建 | Next.js 升级至 `16.4.6`，更新依赖锁定文件 |
| 2026-11-17 | 预算计数 | 修复并发冷启动时历史 Key 用量被重复累加、导致错误 `429` 的问题 |
| 2026-11-12 | 邮件设置 | 移除企业版邮件事件设置入口及不可用的企业 API 客户端 |
| 2026-11-12 | OSS 构建 | 继续移除企业目录、企业 Python 模块和企业运行时挂载 |

当前本地构建验证使用标签：

```text
litellm:v1.109.0-holiday-cny-20261117-coldseedfix
```

发布到镜像仓库前，应根据实际 Registry、发布日期和提交哈希使用不可变标签。

## 项目状态

本项目处于持续开发和验证阶段。节假日日历、费用计算、预算限制和管理后台功能会直接影响计费结果，正式环境上线前应完成以下工作：

- 使用实际模型价格和业务请求进行回归测试。
- 验证数据库备份、升级和回滚流程。
- 对认证、密钥管理、网络边界和日志脱敏进行安全评审。
- 审查新增代码、第三方依赖和资源的许可证。

本项目不保证与上游 LiteLLM 的功能、API 或发布节奏完全一致，也不代表 Berri AI 或 LiteLLM 官方提供商业支持、安全承诺或合规背书。

## 主要特性

### 管理后台完整中文化

- 管理后台支持 English 和简体中文切换。
- 首次访问根据浏览器语言选择初始语言。
- 用户语言选择会保存在浏览器中，刷新后继续生效。
- 中文化覆盖登录、导航、首页、API Key、预算、用户、团队、组织、访问组、模型、供应商、守护栏、工具、MCP、Skills、Agents、策略、工作流、记忆、遥测、费用追踪、成本优化、路由设置、日志、提示词、标签、向量存储和 Playground 等主要页面。
- 覆盖 Playground 会话管理、模型选择、参数设置、附件、工具调用、推理内容、指标展示、Compliance UI 和 System One 等复杂交互。
- 管理后台金额统一以人民币符号和 `CNY` 代码展示。
- 独立聊天工作区的导航、提示词、输入框、消息操作、集成授权、日志、用量和错误提示均已支持简体中文。
- 用户生成或供应商返回的原始内容仍保持原语言，不会被自动翻译。

上游新增页面和新文案仍需要持续补译。发现遗漏时，可优先检查：

```text
ui/litellm-dashboard/src/i18n/locales/zh-CN/
```

### 护栏能力与命名

本发行版保留适合企业网关直接使用的内置护栏能力，包括 LiteLLM Content Filter、LLM-as-a-Judge、Generic Guardrail API、MCP Security、Tool Permission、Secret Redaction 和 Code Audit。第三方合作护栏适配器及其前端目录不再随仓库发布。

从本版本开始，Decision Model 不再作为护栏 Provider 提供。通用 `/v1/decisions` 接口和 Auto Router 的决策模型分类能力保持可用，已有 Decisions API 模型不会因为移除护栏入口而失效。

Content Filter 的卡片和 Provider 使用“中文（English）”显示名称，例如 `代码审计（Code Audit）` 和 `密钥脱敏（Secret Redaction）`。API 枚举、配置键和 Provider 值继续使用 `code_audit`、`secret_redaction` 等固定英文标识。

新建护栏默认使用稳定的英文短标识，例如 `code-audit` 和 `secret-redaction`。已有护栏的 `guardrail_name` 不会被自动修改，以免影响 Key、Team、Policy 或其他配置中的引用。

Code Audit 的新发现项会记录命中的具体消息内容块、行号、列号、字符偏移和命中次数，并保存前后有限长度的脱敏上下文。该证据可在独立审计详情中直接查看；原始请求日志仍在时，也可继续打开完整请求进行核对。历史 finding 不会自动补写定位证据。

“已提交护栏”用于团队提交外部 Generic Guardrail API。提交后状态为 `pending_review`，管理员批准后变为 `active` 并初始化护栏，拒绝后变为 `rejected` 且不会执行。

### 策略模板目录

本发行版默认提供适合国内通用场景的 5 个本地策略模板。其余地区、行业和法规专用模板不再包含在本地目录中。

策略模板页提供“同步在线模板”开关。关闭时展示本地精选目录。开启后展示上游完整官方模板目录，获取失败时自动回退到本地目录。该开关按代理实例持久化，只有代理管理员可以修改。配置文件显式设置时以配置为准，离线模式或 `LITELLM_LOCAL_POLICY_TEMPLATES=true` 强制本地目录时开关不可用。

AI 查找模板与模板列表使用同一份有效目录。关闭开关时只检索本地精选模板，开启时检索在线官方模板。

代理管理员可以在策略模板页创建、编辑和删除自定义模板。自定义模板只引用系统中已经存在的护栏，不内嵌或自动创建护栏配置。新建策略时也可以把当前策略配置单独保存为模板，不会同时创建或启用策略。

自定义模板显示“自定义”来源，官方模板保持只读。模板分类由管理员填写，侧栏根据当前有效模板的分类动态计算。AI 查找模板同时检索官方模板和自定义模板。

新建或编辑自定义模板、以及把策略保存为模板时，可以使用“AI 推荐分类”。系统会把当前有效模板的全部分类交给所选模型判断，优先复用已有分类，没有合适分类时才建议新分类。推荐结果带有现有分类或新分类标记和推荐理由，管理员确认应用后才会写入模板，保存前仍可继续手动调整。

### 移除 LiteLLM Blog 集成

本发行版移除了管理后台 Blog 下拉入口、首页“LiteLLM 新动态”和“最新动态”模块，以及公开接口 `GET /public/litellm_blog_posts`。

升级后：

- 该接口返回 `404`。
- 代理不再访问 `https://docs.litellm.ai/blog/rss.xml`。
- `LITELLM_BLOG_POSTS_URL` 和 `LITELLM_LOCAL_BLOG_POSTS` 不再生效。
- Python 包中不再包含 `litellm/blog_posts.json` 本地备份。

### 移除在线版本通知

本发行版移除了管理后台顶部通知铃铛、固定 Auto Router 公告，以及 `GET /get/latest_release_info` 在线版本检查接口。

升级后：

- 管理后台不再自动比较当前版本与 LiteLLM 最新发布版本。
- 代理不再为此功能访问 `docs.litellm.ai/release_notes/rss.xml` 或 GitHub Releases API。
- `GET /get/latest_release_info` 返回 `404`。
- `LITELLM_DISABLE_LATEST_RELEASE_CHECK` 不再生效。
- 该通知铃铛原本只展示版本更新和 Auto Router 公告，不承载预算、请求失败或团队告警；这些功能不受影响。

### 移除 Moyai 快速连接

本发行版移除了工作区菜单中的 Moyai 入口、独立 Moyai 页面、管理设置中的连接状态，以及 `POST /moyai/connect/start` 和 `POST /moyai/connect/exchange` 快速连接接口。

升级后：

- 两个 Moyai 快速连接接口返回 `404`。
- AI 网关、模型、虚拟密钥、预算、用量、聊天、智能体、MCP 和日志功能不受影响。
- 不再读取 `moyai_url` UI 设置，也不需要数据库迁移。
- 数据库中已有的 `moyai_url` 配置和此前创建的外部连接密钥不会自动删除。

### 移除 Beta 模型排行榜与 Lens

本发行版移除了管理后台侧边栏中的 Beta“模型排行榜”和“Lens”入口，以及对应的独立页面和后端接口。

升级后：

- `/ui/model-insights`、`/ui/lens`、`GET /model-insights` 和 `GET /model-insights/tasks` 不再可用。
- Lens 管理端代理、追踪读取/查询接口、内部消费日志导出和相关运行时中间件已移除。
- Claude Code 网关使用的 OTLP `POST /v1/traces`、`POST /v1/logs` 接收能力保留，不影响该网关。
- 用量页、模型调用、消费日志、计费、预算、认证、团队和用户管理不受影响。
- 每日模型用量汇总仍会正常写入，供现有用量统计和后续分析使用。
- 数据库中的 `LiteLLM_Lens*` 历史表和迁移记录暂不自动删除，已有数据会保留；本次升级不需要额外数据库迁移。
- 部署模板中的 Lens 连接环境变量、Ingress 路由、Docker tracing 示例、CI 分片和 Grafana 导出面板已移除。

### 移除学习资源入口

本发行版移除了管理后台“开发工具”分组中的“学习资源”入口。该入口原本只在浏览器中打开上游 `https://models.litellm.ai/cookbook`，不经过 LiteLLM Proxy，也没有对应的后端接口或配置。

API 参考、AI 中心、响应缓存和其它开发工具不受影响。

### Key 用量与预算计数修复

本项目修复了一个会导致 Key 被错误拦截的预算计数问题。

问题表现为：

- 数据库中的真实消费约为 `724`。
- `429` 错误却显示当前消费约为 `1448`。
- 实际消费尚未达到 `max_budget`，Key 仍然持续收到 `Budget has been exceeded`。
- 单容器、单 worker、未配置 Redis 时同样可以触发。

根因位于冷启动预算计数器初始化路径。数据库读取暂时失败时，fallback 使用缓存中的历史消费进行加法。多个并发请求可能同时执行该 fallback，导致同一份历史消费被累加多次。

当前实现将 fallback 基线写入纳入 per-counter 锁，并使用一次性初始化语义：

- 历史消费只用于建立计数器基线。
- 基线只写入一次，不再通过增量加法重复累加。
- 请求产生的新费用仍按真实金额正常累加。
- Redis 模式使用 `SET NX` 保持跨进程初始化的一致性。
- 纯内存模式使用同一进程锁，适用于单 worker 部署。

升级到包含此修复的镜像后需要重建 LiteLLM 进程。进程内旧的错误计数器会在重启后清除。如果数据库中的 Key `spend` 字段本身已经被写错，仍需通过 Key Spend 重置功能修正持久化数据。

单 worker 可以继续使用纯内存状态。存在多个 worker、多个副本或严格全局预算控制时，仍建议配置 Redis。

### Key 金额档位响应提醒

管理后台可以在团队成员设置中配置成员 Key 的默认响应提醒档位和提醒周期，在单个 Key 上选择继承团队默认值或设置自己的多档金额。每个档位包含 CNY 金额和可选的补充内容，达到档位后仍允许继续调用接口。旧版纯数字档位继续兼容，读取时视为补充内容为空。

每个预算周期内，每个档位只提示一次。Key 的花费首次达到一个或多个新档位后，下一次模型请求不会调用上游模型，而是返回一次 HTTP `400 Bad Request`。OpenAI 兼容接口的响应正文如下

```json
{
  "error": {
    "message": "当前 Key 已达到 ￥1.5 金额档位，请及时充值",
    "type": "budget_notice",
    "param": null,
    "code": "notice"
  }
}
```

固定消息开头为 `当前 Key 已达到 ￥${threshold} 金额档位`。管理员填写了补充内容时，网关在后面拼接中文逗号和该内容。`code` 固定为 `notice`。响应同时携带 `x-should-retry: false`。这里使用 400 而不是 409，因为部分常见编码客户端会自动重试 409，立即重发会消费一次性提醒并让错误被掩盖。400 会让客户端停在错误界面并展示提醒，用户重新发送同一请求即可继续调用模型，后续请求不会重复收到该档位的提醒。

团队可以设置 `team.metadata.key_budget_notice_prefix_template`，完整替换提醒开头，例如 `提醒：成员 Key 本月已达到 ￥${threshold}`。模板必须包含 `${threshold}`，最长 200 个字符，不能换行或包含控制字符，也不能使用其他占位符。模板为空或未配置时使用系统默认开头。档位补充内容仍会接在模板结果之后，中间使用中文逗号。仪表盘、创建 Key 和编辑 Key 的预览都使用同一模板生成实际文案。

响应还会携带以下结构化 Header

```text
x-litellm-budget-notice: 1.5
x-litellm-budget-notice-code: notice
x-litellm-budget-notice-content: %E8%AF%B7%E5%8F%8A%E6%97%B6%E5%85%85%E5%80%BC
x-litellm-budget-notice-spend: 2
x-litellm-budget-notice-source: team
```

`content` 是补充内容的 UTF-8 百分号编码，内容为空时不返回该响应头。`source` 为 `team` 时表示使用团队默认档位，为 `key` 时表示使用 Key 自定义档位。Key 自定义档位会完全覆盖团队档位，两者不会合并。一次跨过多个档位时只返回最高档位的提醒，并同时把已跨过的档位标记为已提醒。

团队设置 `key_budget_notice_period: monthly` 后，每个成员 Key 单独累计当前自然月的消费。月度提醒窗口复用 `LiteLLM_BudgetWindowSpend` 和现有费用窗口写入、缓存恢复链路，但使用独立的内部窗口类型，不写入 Key 的 `budget_limits`，不会改变 `max_budget`、强制预算拦截或团队预算周期。自然月按代理配置的预算时区在每月 1 日切换。未配置团队提醒周期时，继续按 Key 自身的 `budget_reset_at` 周期提醒；两者都未配置时为整个 Key 生命周期。

Anthropic `/v1/messages` 使用 Anthropic 错误信封，`error.type` 为 `invalid_request_error`，并保留 `litellm_error_type: budget_notice` 与 `litellm_error_code: notice`。预检查覆盖 Chat Completions、Responses、文本补全、Responses 压缩、Google 内容生成、通用推理透传和 Anthropic Messages，不会在响应读取、嵌入等管理或其他非推理路由上触发。预检查位于基础请求校验和资源授权之后、guardrails 与上游模型调用之前，基础校验失败的请求不会消耗档位。

`max_budget` 仍然是独立的硬预算上限，达到后继续按原有规则拒绝请求并返回 `budget_exceeded`。

补充内容最多 120 个字符，不能包含换行或控制字符。

当前实现不要求 Redis。每次提醒发送前会在 `LiteLLM_BudgetNoticeDelivery` 中按 `Key 哈希 + 周期 + 档位` 原子写入唯一记录，因此进程重启、多个 worker 和多个客户端共享同一份已发送状态，不会重复提醒。月度窗口消费保存在 `LiteLLM_BudgetWindowSpend`，内存或 Redis 只作为读取加速。

管理界面在创建和更新 Key 时提交以下顶级字段

```text
budget_notice_thresholds
inherit_team_budget_notice
```

后端会把它们保存到 `key.metadata.budget_notice_thresholds` 和 `key.metadata.inherit_team_budget_notice`。团队默认档位、提醒周期和开头模板保存在 `team.metadata.key_budget_notice_thresholds`、`team.metadata.key_budget_notice_period` 与 `team.metadata.key_budget_notice_prefix_template`。

代理的默认 CORS 配置会暴露上述结构化 Header 和 `x-should-retry`。如果部署覆盖了 CORS 配置，需要保留这些响应头。非浏览器调用方可以解码补充内容并在自己的产品中展示提示。

### Aria 管理员工具目录与用户成本分析

- 管理员可以在 Aria 面板中打开 Tools 目录，查看当前账号实际可用的全部内置和自定义工具、用途、读写属性以及执行前是否需要确认。
- Aria 工具目录支持中英文界面，技术标识保留原名。每个工具名称旁带有说明图标，中文界面下悬停或键盘聚焦可查看详细中文释义，英文界面显示对应英文说明，便于管理员在让 Aria 执行前确认工具用途、权限范围和是否需要审批。
- 自托管和个人版不要求企业授权，非只读 Proxy Admin 即可进入管理员 Aria 工具模式，只读查看者仍保持用量查询模式。依赖企业授权的三份费用报表仅在授权可用时提供给模型和 Tools 目录。
- 自定义工具带有 Custom 标签，便于区分上游内置能力和本项目新增能力。
- 单次 Aria 请求最多执行 32 次工具动作，并额外预留一轮用于生成最终汇总。支持把开始使用至今等跨周期问题拆成多个月度查询后继续分析，同时保留明确的循环终止边界。
- 新增自定义只读工具 `get_monthly_usage_comparison`，由服务端按不超过 366 天的窗口读取用量并聚合为最多 36 个自然月，返回每月费用、请求量、Token、环比变化、当月主要模型及整体模型变化，并可作为 `monthly_spend` 图表的数据源，适合跨月和开始使用至今的对比分析。
- 新增只读工具 `analyze_user_spend_anomalies`，对比指定用户当前周期与上一等长周期，分析费用增长、上下文规模、输入输出比、缓存复用、失败率、费用集中度和多 provider 分流。
- 新增只读工具 `get_session_cost_summary`，按费用排列用户会话，或下钻单个会话的请求数、费用、token、缓存、失败、模型切换和上下文增长情况。
- 新增只读工具 `analyze_user_workload`，从指定用户的高费用会话中采样少量高费用请求，只提取已保存消息里的 user 文本片段，并结合请求费用、Token、模型和采样原因解释用户让 AI 做了什么以及费用为何较高。可传入该用户的业务范围进行对照，未传入时只解释实际工作和费用驱动。
- `analyze_user_spend_anomalies` 和 `get_session_cost_summary` 只读取聚合用量和请求元数据。`analyze_user_workload` 的消息内容来自已开启持久化的请求记录，只返回有界的 user 消息摘录，不返回 system、assistant、tool 消息或响应正文。统计信号只用于提示人工复核，不作为业务用途违规的结论。

### Aria 模型白名单与可用性验证

在 `general_settings` 中配置 `aria_agent_models` 后，Aria 使用严格展示模式。worker 只会检查当前账号可见且位于白名单中的聊天模型，并复用当前账号的团队、管理员、模型访问、区域、继承标签、key/team 别名和层级 `router_settings` 上下文，逐一对该模型当前可路由的全部部署发送带严格函数定义和 `max_tokens: 64` 的 `/chat/completions` 预检。预检禁用路由响应缓存。只有每个可路由部署都返回有效 `function` 调用、非空调用 ID、匹配的 `aria_model_probe` 函数名和严格 `{"status":"ready"}` 参数时，模型才会出现在 Aria 下拉框中，普通文本回复、无法调用工具或被网关丢弃工具参数的部署不会展示。

```yaml
general_settings:
  aria_agent_models:
    - deepseek-flash
    - claude-sonnet-5-5
```

验证成功结果按有效路由上下文和全部可路由部署保存在当前 worker 进程内，直到模型、权限、别名、区域、标签、全局或层级 `router_settings`、或者白名单配置变化、或者 worker 重启。探测最多并行 4 个模型组，同一模型组内的部署依次验证，失败后按带抖动的指数退避重试，最长间隔 5 分钟。Aria 运行中遇到明确的模型不存在 404 时，普通用户和管理员会话都会上报服务端；服务端确认该模型仍在白名单且对上报者可见后，只对上报者身份临时隐藏该模型，不影响同团队其他用户，5 分钟后重新预检，前端随后自动选择下一个已验证模型。未配置 `aria_agent_models` 时继续使用原有动态模型发现逻辑，不执行主动预检。管理端和推理端不在同一 origin 时，已配置白名单会直接失败关闭，不会回退到全量动态模型发现。预检会使用网关配置的上游凭据产生很小的模型调用，因此只应把确认需要提供给 Aria 的模型加入白名单。

### 官方账单对齐用量导出

团队用量页面支持“官方账单对齐”导出模式。该模式在一次请求中同时上传 DeepSeek CSV 和智谱 XLSX，并生成一份合并后的 XLSX。

- DeepSeek 归并为 `deepseek-flash` 和 `deepseek-v4-pro` 两个官方模型。
- DeepSeek 旧模型名 `deepseek-v4-flash`、`deepseek-v4-flash-vision-exp` 仍可调用，并按 Flash 价格归并到 `deepseek-flash`。
- 智谱按上传账单中的 `模型编码（推理专用）` 动态归并，不预设固定模型列表。
- 智谱 `search-prime`、`web-reader` 等应用组件计入官方总额，并按模型费用占比分摊，不输出独立模型行。
- 网关公开模型与实际 LiteLLM Model Name 从 Router 自动读取。只有唯一落到一个官方模型时才自动映射，出现歧义时停止导出。
- 网关有费用时按原始 Spend 占比分摊；网关费用为 0 时按 Prompt + Completion Tokens 分摊；Token 也为 0 时按请求次数分摊。
- 请求数、成功失败数、Token 数和每日汇总保持网关原值。
- 对齐结果只用于本次导出，不修改 SpendLogs、每日汇总、预算或限流。

智谱需要配置当前实例对应的账单 `apiKey` 标识：

```yaml
general_settings:
  provider_bill_reconciliation:
    zhipu_billing_api_key: os.environ/ZHIPU_BILLING_API_KEY
```

`zhipu_model_aliases` 仅用于自动映射无法唯一判断的覆盖场景，不再需要维护完整的网关别名列表。

完整格式、费用口径和接口说明见 [官方账单对齐用量导出方案](docs/official-bill-aligned-usage-export.md)。

### DeepSeek 原生 Responses API

DeepSeek 为 `deepseek-flash` 和 `deepseek-v4-pro` 提供原生 `/responses` 接口。LiteLLM 默认继续把 DeepSeek 的 `/v1/responses` 请求桥接到 Chat Completions，只有部署在 `model_info.supported_endpoints` 中明确声明 `/v1/responses` 时才使用原生透传。

```yaml
model_list:
  - model_name: deepseek-native
    litellm_params:
      model: deepseek/deepseek-flash
      api_key: os.environ/DEEPSEEK_API_KEY
    model_info:
      supported_endpoints:
        - /v1/chat/completions
        - /v1/responses
      deepseek_tool_history_compat: true
```

原生路线保留 DeepSeek 返回的 `phase`、`reasoning_text` 事件和未知扩展字段，并关闭 LiteLLM 误判为支持的原生 file search 与 WebSocket。`deepseek-chat`、`deepseek-reasoner` 等旧模型不会进入该路线。

工具按 DeepSeek 的模型能力校验。`function` 两者都支持，`custom` 仅支持 `apply_patch`，客户端执行的 `tool_search` 仅支持 `deepseek-flash`，`web_search` 仅支持 `deepseek-v4-pro`。启用 `drop_params` 时会记录告警并移除其他工具，避免 Codex 自带的额外自定义工具导致整个请求失败；关闭 `drop_params` 时返回 `400`。DeepSeek 会忽略 `parallel_tool_calls` 和 `max_tool_calls`，客户端不能依赖这两个参数改变上游行为。

Codex 在裁剪历史或中断工具调用后，可能留下缺少结果的 `function_call`，或在工具调用与结果之间插入 assistant 消息。DeepSeek 要求 assistant 消息位于对应工具调用之前，因此原生路线会重排这一顺序，移除重复项和孤立工具项并记录告警。完整的调用与结果对保持不变。该兼容处理通过 `model_info.deepseek_tool_history_compat` 独立控制，默认开启。待 Codex 与 DeepSeek 对齐历史顺序后，可将其设为 `false` 关闭清理和重排，同时继续保留 `/v1/responses` 原生透传、工具能力校验和参数校验。

DeepSeek 原生 Responses API 是无状态接口，不支持 `previous_response_id`、`conversation`、`store=true` 和 `background=true`。原生路线收到这些请求时会返回 `400`，避免 LiteLLM 静默删除参数后丢失上下文或异步任务语义。客户端需要每轮发送完整历史，或显式使用 `use_chat_completions_api=true` 继续走 LiteLLM 保存和重放的桥接路线。

原生透传只解决 Responses 协议语义保留问题，不会改变模型是否遵守 Codex 的 `commentary` 输出约定。

### 中国节假日感知的分时计费

- 支持在 `off_peak_pricing` 中通过 `holiday_calendar: china` 启用中国节假日日历。
- 内置 2026 年中国法定节假日日期，覆盖元旦、春节、清明、劳动节、端午、中秋和国庆。
- 节假日日期按 `Asia/Shanghai` 时区计算，并按供应商本地自然日应用全天错峰价格。
- 支持通过 `holiday_dates` 添加额外日期，并与命名日历取并集。
- 支持通过 `weekday_timezone` 指定星期和节假日日期所使用的 IANA 时区。
- 对未知日历名称进行校验，避免静默使用错误价格。

示例配置：

```yaml
model_list:
  - model_name: china-off-peak-model
    litellm_params:
      model: openai/gpt-4.1
      api_key: os.environ/OPENAI_API_KEY
      model_info:
        off_peak_pricing:
          holiday_calendar: china
          weekday_timezone: Asia/Shanghai
          windows:
            - hours_utc: "16:30-00:30"
              weekdays: [1, 2, 3, 4, 5]
          input_cost_per_token: 0.0000005
          output_cost_per_token: 0.000002
```

未配置的价格字段会回退到标准价格。实际配置时请根据供应商价格和部署方式调整费率。

### 节假日日历审核与发布

- 从中国政府网正式通知中解析节假日日期。
- 仅接受 `https://*.gov.cn` 来源，并在拉取过程中校验重定向目标。
- 新日历先进入 `pending` 状态，管理员审核确认后才进入 `active` 状态并影响计费。
- 保存通知来源、内容哈希、确认人和确认时间，便于审计与复现。
- 支持配置版本号与乐观锁，避免多人同时修改时互相覆盖。
- 可记录节假日确认审计日志，并向其他实例广播配置变更。
- 提供年度补全任务，缺少下一年度数据时创建待审核项，不会自动猜测日期。

管理端接口：

```text
GET  /config/off_peak_holiday_calendars
POST /config/off_peak_holiday_calendars/{calendar_name}/refresh
POST /config/off_peak_holiday_calendars/{calendar_name}/{year}/confirm
```

读取接口面向管理员和只读管理员，写入及确认接口仅允许代理管理员调用。

### 企业版邮件事件设置清理

OSS 后台不再挂载企业版邮件事件设置组件，也不再暴露对应后端不存在的接口客户端。

本次清理包括：

- 移除 `EmailEventSettings` 企业邮件事件设置卡片。
- 移除 `/email/event_settings` 相关 GET、PATCH 和 reset 客户端方法。
- 移除仅用于企业邮件事件设置的 TypeScript 类型。
- 同步更新生成后的 API schema 和相关测试。

以下开源邮件配置仍然保留：

- SMTP 服务器配置。
- SMTP 发件人和认证信息。
- OSS 邮件告警配置。
- 预算和相关告警邮件配置。

### 消费日志清理与删除前归档

管理后台的“设置 -> 管理设置 -> 日志设置”支持分别设置消费日志和代码审计的保留周期。超过保留周期的数据可按每天、每周、每月或自定义 Cron 执行清理，执行时间使用单独的 IANA 时区，默认 `Asia/Shanghai`。

启用“清理前保留压缩备份”后，清理任务会按批次执行：

```text
锁定过期记录
-> 写入 CSV.GZIP
-> 写入 SHA256 manifest
-> 将文件和目录项持久化
-> 删除同一批数据库记录
```

任一批次的归档失败时，该批次不会退回到直接删除。已经成功归档并删除的先前批次不会恢复，因此整个清理任务不是单事务，但每个批次都保证“先归档、后删除”。

归档根目录必须挂载到 LiteLLM 容器。例如在 Compose 中增加：

```yaml
services:
  litellm:
    volumes:
      - /opt/litellm/backups:/opt/litellm/backups
```

默认允许根目录是 `/opt/litellm/backups`，可通过 `LITELLM_LOG_ARCHIVE_ROOT` 修改。页面的“服务器保存位置”必须位于该根目录之下，例如 `/opt/litellm/backups/cleanup`。保存设置时，服务会创建目标目录并检查写权限和剩余空间。

同一张表在一次清理中使用一个实际数据日期范围目录。所有批次文件平铺在该目录中，通过运行 ID、表类型和批次号保证唯一：

```text
/opt/litellm/backups/cleanup/
  20260812-20261102/
    run_...__spend_logs__batch_000001.csv.gz
    run_...__spend_logs__batch_000001.manifest.json
    run_...__spend_logs__batch_000002.csv.gz
    run_...__spend_logs__batch_000002.manifest.json
    run_...__spend_log_tool_index__batch_000001.csv.gz
    run_...__spend_log_tool_index__batch_000001.manifest.json
```

消费日志和代码审计的保留周期不同，因此可能生成不同日期范围目录。代码审计归档还会包含 `LiteLLM_CodeAuditRun` 和关联的 `LiteLLM_CodeAuditFinding`。每个 manifest 记录整体日期范围、当前批次精确起止时间、时区、归档表和文件 SHA256。

“立即执行一次（使用已保存设置）”会在后台启动完整清理任务，仅允许 Proxy Admin 调用 `POST /config/cleanup/run-now`。该操作会实际删除满足保留规则的数据，不是只生成备份。运行受批次大小、最大批次、批次超时和总运行预算限制，达到上限时剩余数据留待下一次执行。

PostgreSQL 的 `DELETE` 只将行标记为可回收，不会缩小表文件，因此清理后 `pg_total_relation_size()` 保持不变是正常现象。空间通常由后续写入或 autovacuum 复用；需要归还操作系统空间时，应在维护窗口执行 `VACUUM FULL` 或使用 `pg_repack`。生产环境应监控 `n_dead_tup`、表高水位和磁盘剩余空间，而不是仅以文件大小是否立即下降判断清理是否成功。

### 中国网络环境构建优化

- Docker 构建支持国内可访问的容器镜像地址。
- 支持通过代理参数完成依赖下载。
- 支持 `UI_SOURCE_STAGE=ui-prebuilt` 使用已构建的静态 UI，避免重复执行前端构建。
- 保留上游多阶段构建、依赖锁定和镜像摘要校验机制。
- Docker 镜像固定使用 Python 3.12，避开 Python 3.13 下 Prisma 客户端生成模块的随机崩溃。
- 前端当前使用 Next.js `16.4.6` 和更新后的 lockfile。

## OSS-only 发行范围

本发行版只包含 MIT 许可的开源代码、本项目新增的中国本地化修改，以及这些代码所依赖的第三方公开组件。

为确保可以公开分发，本发行版已主动移除：

- 上游商业目录 `enterprise/`。
- `litellm-enterprise` Python 依赖及对应 workspace 配置。
- 构建后安装的 `litellm_enterprise` Python 模块。
- 各 Dockerfile 中的企业目录复制和运行时挂载。
- `litellm/proxy/enterprise` 兼容链接。
- 仅用于企业 UI 构建的 `docker/build_admin_ui.sh`。
- 企业版邮件事件设置 UI 和不可用的企业 API 客户端。
- 策略关联页的企业版功能提示文案。

以下上游企业功能不属于本发行版的服务范围：

- 企业 SSO、企业认证扩展和企业管理路由。
- 企业项目管理、托管文件、托管向量存储及相关接口。
- 企业邮件事件管理、PagerDuty 等企业告警回调。
- 企业版 Secret Detection、Guardrail 和安全扩展。
- 其他依赖 `litellm_enterprise` 或企业许可证的功能。

设置 `LITELLM_LICENSE` 不会恢复这些功能，因为对应企业代码并未包含在镜像中。需要这些能力时，请使用 LiteLLM 官方产品或取得 Berri AI 的正式授权。

## 快速开始

获取本项目：

```bash
git clone https://github.com/BoneWX/litellm-china-oss.git
cd litellm-china-oss
```

准备环境变量：

```bash
cp .env.example .env
```

至少需要配置：

- PostgreSQL 数据库地址。
- `LITELLM_MASTER_KEY`。
- 代理管理员账号或认证方式。
- 模型供应商 API Key。
- 需要使用邮件告警时的 SMTP 配置。

不要将 `.env`、API Key、数据库密码或生产日志提交到仓库。

安装、数据库、认证和代理启动方式整体沿用上游 LiteLLM 文档：

- [LiteLLM 文档](https://docs.litellm.ai/)
- [LiteLLM Proxy 快速开始](https://docs.litellm.ai/docs/simple_proxy)

### Docker Compose

仓库提供基础 `docker-compose.yml`。实际部署时建议使用独立的 `config.yaml`、生产数据库密码和固定镜像标签。

```bash
docker compose up -d --build
```

镜像保持上游 `4000/tcp` 端口，并按上游方式配置数据库、主密钥、模型和认证。

单机生产环境的分体 Compose 部署见 [单机 LiteLLM 分体部署](docs/componentized-docker-deployment.md)。该方案继续使用 Docker Compose，不引入 Kubernetes，只使用 `green` 配置，并把完整 LiteLLM runtime、UI 和一次性数据库迁移拆成三个构建与发布产物。文档包含镜像入口、配置与密钥边界、现有数据卷保留方式和迁移步骤。

### 构建镜像

完整构建：

```bash
COMMIT_SHA=$(git rev-parse --short HEAD)

docker build \
  -t "litellm:v1.109.0-china-${COMMIT_SHA}" \
  .
```

使用已生成的前端静态文件时：

```bash
test -d ui/litellm-dashboard/out

docker build \
  --build-arg UI_SOURCE_STAGE=ui-prebuilt \
  -t "litellm:v1.109.0-china-${COMMIT_SHA}" \
  .
```

如果 `ui/litellm-dashboard/out/` 不存在，需要先执行前端构建，或者移除 `UI_SOURCE_STAGE=ui-prebuilt` 让 Dockerfile 执行默认的 `ui-builder` 阶段。

### 发布镜像

发布前应使用不可变标签，并记录提交哈希：

```bash
git rev-parse HEAD

docker image inspect \
  "litellm:v1.109.0-china-${COMMIT_SHA}" \
  --format '{{.Id}} {{.Os}}/{{.Architecture}}'
```

不要只发布 `latest` 标签。建议同时保留版本、日期和短提交哈希，例如：

```text
litellm:v1.109.0-china-20261117-5a410421
```

单机生产环境使用本地发布脚本，不依赖 GitHub Actions 或 Jenkins：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1 -Upload
```

脚本在 Windows 上构建 runtime、UI 和 migrations，生成镜像归档、SHA256、版本清单及部署包，再通过办公网络传到目标服务器。发布包内的 `prepare-production-host.sh` 可以幂等创建状态目录和模板、从旧单体容器导入环境文件，并检查镜像、外部卷、网络、端口、证书、密钥引用和备份权限。内网旧布局可使用 `--internal` 保留原 Nginx 路由并转换数据库服务名。全部预检通过后，首次切换由 `first-cutover-production.sh` 停止完整旧项目并在失败时恢复，后续升级由 `deploy-production.sh` 完成备份、迁移、切换和健康检查。具体命令与失败项处理见[单机 LiteLLM 分体部署](docs/componentized-docker-deployment.md)。

## 测试

运行 Key 用量和冷启动计数相关测试：

```bash
python -m pytest \
  tests/unit/proxy/proxy_server/test_spend_counters.py \
  tests/unit/proxy/db/test_spend_counter_reseed.py
```

运行节假日、分时计费相关测试：

```bash
python -m pytest \
  tests/unit/litellm_core_utils/llm_cost_calc/test_llm_cost_calc_utils.py \
  tests/unit/proxy/common_utils/test_china_holiday_notice.py \
  tests/unit/proxy/common_utils/test_holiday_calendar_manager.py
```

运行前端单元测试和类型检查：

```bash
cd ui/litellm-dashboard
npm ci
npm run test:unit
npm run typecheck
```

提交前建议执行仓库要求的完整检查：

```bash
make check
```

涉及计费、预算、认证、并发、数据持久化或安全边界的修改应单独评审，并保留修复前后的验证结果。

## 目录说明

本项目的主要定制位于：

```text
litellm/litellm_core_utils/llm_cost_calc/holiday_calendars.py
litellm/models/holiday_calendar.py
litellm/proxy/common_utils/china_holiday_notice.py
litellm/proxy/common_utils/holiday_calendar_manager.py
litellm/proxy/management_endpoints/holiday_calendar_endpoints.py
litellm/proxy/db/spend_counter_reseed.py
litellm/proxy/proxy_server.py

tests/unit/proxy/proxy_server/test_spend_counters.py
tests/unit/proxy/db/test_spend_counter_reseed.py

ui/litellm-dashboard/src/i18n/
ui/litellm-dashboard/src/i18n/locales/zh-CN/
ui/litellm-dashboard/src/components/LanguageToggle/
ui/litellm-dashboard/src/utils/currency.ts
ui/litellm-dashboard/src/app/(dashboard)/cost-tracking/_components/HolidayCalendarSettings.tsx
```

`README.upstream.md` 保留上游 README，便于比较和同步。其余代码来自上游 LiteLLM 或与之配套的第三方依赖。

## 与上游同步

建议保留两个远程仓库：

```text
origin   本项目自己的仓库
upstream BerriAI/litellm
```

本仓库为了保持公开历史干净，没有携带上游的完整提交历史，因此不能直接把 `upstream/main` 合并进来，否则可能重新引入企业目录和企业依赖。

同步时应先获取并审查上游差异：

```bash
git fetch upstream --prune
git diff d5ca88900c4ec558fdf9c7f9084484896221a366..upstream/main --stat
```

只选择与本项目相关的开源修改，在新的功能分支中重新应用，并排除以下路径：

```text
enterprise/
litellm/proxy/enterprise
```

定制功能或上游同步应放在独立分支中开发和验证：

```bash
git switch -c litellm_my_change main
git push -u origin litellm_my_change
```

## 来源与归属

### 上游项目

- 项目：LiteLLM
- 仓库：[https://github.com/BerriAI/litellm](https://github.com/BerriAI/litellm)
- 版权：Copyright (c) 2023 Berri AI
- 本项目基线版本：`1.109.0`
- 基线提交：`d5ca88900c4ec558fdf9c7f9084484896221a366`
- 原始开发 Fork：[BoneWX/litellm](https://github.com/BoneWX/litellm)

### 本项目修改

- 独立仓库：[BoneWX/litellm-china-oss](https://github.com/BoneWX/litellm-china-oss)
- 维护者：BoneWX
- 主要方向：中国节假日日历、错峰计费、完整中文界面、人民币展示、OSS-only 构建以及预算计数正确性修复
- 发行形式：不包含 Berri AI 商业企业组件的 OSS-only 构建
- 修改内容：见 Git 提交历史和本文件“主要特性”章节

## 许可证

除上游明确标注为其他许可证的内容外，本项目采用 MIT 许可证。上游 `LICENSE` 当前说明：

- `enterprise/` 目录（如果存在）受该目录内单独的许可证约束。
- 其他内容采用 MIT 许可证。

本 OSS-only 发行版不包含 `enterprise/`。保留该说明是为了保存上游许可证原文和归属信息。

分发本项目时应保留：

- 原始 `LICENSE` 文件。
- `Copyright (c) 2023 Berri AI` 版权声明。
- 本项目对源代码所作修改的说明。
- 第三方依赖各自的许可证和 NOTICE 文件。

本文件不构成法律意见。发布到 PyPI、Docker Registry 或其他包平台前，应确认包名、品牌使用、镜像许可和所有依赖许可证。

## 商标与官方关系

LiteLLM 名称、Berri AI 名称、Logo 及相关商标归其各自权利人所有。本项目使用这些名称仅用于说明代码来源和兼容关系。

本项目不是 LiteLLM 官方发行版，也不应暗示 Berri AI 对本项目提供维护、认证、担保或商业支持。

## 安全问题

请勿在公开 Issue 中提交以下内容：

- API Key、数据库密码或主密钥。
- 生产日志和用户数据。
- 未修复的安全漏洞细节。

安全相关问题应优先通过维护者提供的私密渠道报告。若问题来自未修改的上游代码，也应同时评估是否需要报告给 [BerriAI/litellm](https://github.com/BerriAI/litellm)。

## 参与贡献

提交前请：

1. 从本项目最新 `main` 创建功能分支。
2. 保持修改范围清晰，避免提交日志、缓存、压缩包和本地配置。
3. 为行为变化补充测试。
4. 说明修改原因、影响范围和测试结果。
5. 确认新增代码和资源允许以 MIT 许可证发布。

涉及计费、预算、认证、并发、数据持久化或安全边界的修改应单独评审。

---

**English summary:** This is an unofficial, community-maintained LiteLLM derivative focused on China holiday-aware off-peak pricing, a complete Simplified Chinese admin dashboard, CNY display, OSS-only packaging, and spend-counter correctness. It is based on `BerriAI/litellm`, preserves upstream MIT attribution, and is not endorsed by Berri AI.
