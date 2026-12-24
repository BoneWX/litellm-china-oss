# 官方账单对齐用量导出方案

状态：方案已确认，已实现

## 1. 背景

财务通常从 LiteLLM 的团队用量页面选择 `Day-by-day by team and model` 导出数据。当前导出的花费来自网关每日消费汇总，可能与 Provider 官方账单存在差异。

当前需要支持两类账单：

- DeepSeek 可以根据不同 API Key 导出账单。
- 智谱提供一个包含多个 `apiKey` 标识的完整账单，两个 LiteLLM 实例需要从同一账单中过滤出自己的费用。

本方案只调整财务导出，不改变现有用量页面、原始消费日志、预算、限流和历史每日汇总。

## 2. 目标

- 在导出前上传 DeepSeek 官方费用文件。
- 新增一个官方账单对齐导出模式。
- 保持现有四种导出分组不变，包括按团队、Key、模型和用户。
- 导出中的 Provider 花费合计与上传账单中属于当前 LiteLLM 实例的费用一致到分。
- DeepSeek 归并为 `deepseek-flash`、`deepseek-v4-pro` 两个模型。
- 智谱按官方账单中的模型编码归并，不预设模型数量。
- 团队、用户和 Key 在同一模型内按网关原始花费占比分配。
- 请求数、成功失败数和 Token 数继续使用网关数据，不因费用校对而改变。

## 3. 非目标

- 不修改 `LiteLLM_SpendLogs`。
- 不修改每日用户、团队、组织、标签或 Agent 消费表。
- 不把官方账单用于实时预算或限额判断。
- 不改变普通导出。
- 不要求用量页面展示官方账单或费用差异。

## 4. 官方文件格式

### 4.1 DeepSeek CSV

当前 DeepSeek 费用文件的列为：

```text
user_id
start_time_iso
end_time_iso
model
name
api_key_name
api_key
type
price
amount
```

导入时需要按以下规则理解：

- `start_time_iso` 和 `end_time_iso` 使用 `+08:00`，当前文件每个区间为北京时间的一个自然日。
- `model` 是 DeepSeek 官方模型名。
- `api_key_name` 用于匹配配置中的 Provider 账号别名。
- `api_key` 是掩码值，不能作为网关 Key 的匹配依据。
- `type` 是计量类型。
- `price` 是可选的每单位价格。
- `amount` 是计量数量，不是金额。
- `request_count` 的 `price` 为空，`amount` 表示请求数，不计入费用。
- 其他带 `price` 的行，单行费用为 `price * amount`。
- 同一模型和日期可能出现多个价格，表示高峰与闲时等不同计费区间，必须逐行计算后求和。
- `model` 为空且 `name` 为 `server-tool-search` 的 `function_call` 行属于服务端搜索费用，需要计入官方总额。

当前已知的 `type` 包括：

```text
input_cache_hit_tokens
input_cache_miss_tokens
output_tokens
request_count
function_call
```

### 4.2 智谱 XLSX

智谱费用文件目前包含一个名为 `Cost Details` 的工作表，共 42 列。第一版使用以下列：

```text
账期(自然日)
apiKey
模型编码（推理专用）
产品类型
总消费金额（结算金额加总）
应付金额
已付款金额
币种
请求次数 (仅API)
结算状态（SUCCESS：已结算，WAIT：待结算）
```

导入规则：

- `apiKey` 是账单侧稳定识别标识，不是调用 API 的密钥。
- 每个 LiteLLM 实例只处理配置中属于自己的 `apiKey` 标识。
- `总消费金额（结算金额加总）`作为默认官方费用。
- 当前样例中总消费、应付和已付款完全相等，并且全部为已结算。
- 如果以后出现赠金、信用支付或其他抵扣，需要重新确认官方费用应使用总消费还是实际付款。第一版可以在金额不一致时拒绝导入。
- `模型编码（推理专用）`是官方模型名，导入时去除 LiteLLM 模型字符串中的 Provider 前缀后与它匹配。
- `产品类型`为 `应用组件` 时表示 Provider 侧组件费用，例如 `search-prime` 和 `web-reader`。这类行没有对应的网关模型，需要计入官方总额并按模型官方费用占比分摊，不输出独立模型行。
- 同一模型和日期可以有多行，不要求一行代表一天。
- `请求次数 (仅API)`只用于辅助校验，不替换网关请求数。

### 4.3 账单身份过滤

LiteLLM 不需要知道自己是内网、外网或任何实例名称。每个部署只需要在本地配置中保存属于自己的智谱账单 `apiKey` 标识。

配置要求：

- 配置字段使用 `zhipu_billing_api_key`，保存当前 LiteLLM 对应的一个识别标识。
- 配置字段使用 `zhipu_model_aliases`，保存网关模型别名到智谱官方模型编码的显式映射。
- 导入时只保留 `apiKey` 等于该配置值的账单行。
- 不属于当前实例的标识直接忽略，不需要知道它属于哪个其他实例。
- 当前实例没有任何匹配行时，对齐导出失败。
- 账单中出现其他标识不影响当前实例导出。

`apiKey` 不是调用密钥，但也不建议提交到公开仓库。实际值放在各部署自己的环境配置或 Secret Manager 中，避免和调用模型使用的 API Key 混淆。

## 5. 官方费用标准化

导入后将文件转换为以下标准结构：

```text
bill_date
provider
account_alias
official_model
billing_type
quantity
unit_price
cost
```

费用使用 `Decimal` 计算。禁止先用浮点数汇总再转换为金额。

官方总额为：

```text
provider_bill_rows =
  bill rows whose billing identity belongs to this LiteLLM instance

sum(cost for provider_bill_rows)
```

官方请求数为：

```text
sum(amount where type = request_count)
```

请求数只用于校验和辅助展示，不改变网关请求数。

## 6. 模型映射

### 6.1 DeepSeek

DeepSeek 官方账单只有两个模型。网关导出的模型字符串可能带有 Provider、协议或部署前缀，但对齐导出必须归并为相同的两个官方模型：

| 官方模型 | 网关归并规则 |
| --- | --- |
| `deepseek-flash` | 所有实际由 DeepSeek Flash 提供的模型别名 |
| `deepseek-v4-pro` | 所有实际由 DeepSeek V4 Pro 提供的模型别名 |

对齐导出从 Router 读取公开模型名和实际 LiteLLM Model Name，去除 Provider 前缀后，按官方模型名称中的语义片段唯一匹配。这样新增模型别名不需要修改代码中的精确别名表。

DeepSeek 已通知新调用应使用 `deepseek-flash`。旧模型名 `deepseek-v4-flash`、`deepseek-v4-flash-vision-exp` 仍可调用，但请求由 DeepSeek-V4.1-Flash-1017 提供服务并按 Flash 价格计费，因此这些旧模型名都归并为账单模型 `deepseek-flash`。

例如：

- `deepseek/deepseek-flash` 归并为 `deepseek-flash`
- `deepseek/deepseek-v4-flash` 归并为 `deepseek-flash`
- `deepseek/deepseek-v4-flash-vision-exp` 归并为 `deepseek-flash`
- `deepseek/deepseek-v4-pro` 归并为 `deepseek-v4-pro`

对齐模式只导出这两个官方模型。非 DeepSeek 模型不参与 DeepSeek 官方账单对齐。

当同一个团队、日期、用户或 Key 下存在多个网关模型别名时，按官方模型归并成一行，先汇总原始花费，再应用费用校正。

Router 中的公开模型名如果同时解析到两个官方模型，则视为歧义并停止导出，避免把 Flash 和 Pro 费用错误合并。

出现无法归并到这两个模型的 DeepSeek 费用时，本次导出失败并返回明确错误，不能静默忽略费用。

### 6.2 智谱

智谱账单中的模型通过 `模型编码（推理专用）` 识别。当前样例包含：

```text
glm-5.2
glm-5.3
glm-5.3-flash
glm-5v-turbo
```

网关模型可能包含 `openai/` 等 Provider 前缀。归并时以官方模型名为准，例如：

```text
openai/glm-5.3-flash -> glm-5.3-flash
glm-5.3-flash -> glm-5.3-flash
```

智谱不能硬编码为两个模型。对齐逻辑应遍历过滤后账单中出现的官方模型，并对每个模型分别计算校正系数。

对齐导出会自动读取当前 Router 的公开模型名和实际 base model。例如公开模型 `claude-glm-vision-main` 实际指向 `anthropic/glm-5v-turbo` 时，会自动归并到官方模型 `glm-5v-turbo`。一个公开模型同时指向多个官方账单模型时无法自动判断，需要使用 `zhipu_model_aliases` 覆盖。

## 7. 费用对齐

这里按财务对账处理，不重新计算每条请求的真实费用。官方账单提供控制总额，网关数据提供分摊基础。

先按当前 LiteLLM 实例过滤官方账单，再按官方模型汇总费用。对每个有费用的官方模型 `model`：

```text
official_model_target = sum(official cost for model)
gateway_model_cost = sum(gateway raw spend mapped to model)
model_factor = official_model_target / gateway_model_cost
```

DeepSeek 的 `server-tool-search` 费用没有模型。该费用需要计入总额，但不输出独立行。第一版按两个 DeepSeek 模型的有模型费用占比分配：

```text
deepseek_model_target =
  deepseek_model_cost
  + deepseek_tool_cost
  * deepseek_model_cost
  / sum(deepseek model cost)
```

再计算每个模型的校正系数：

```text
model_factor =
  official_model_target
  / gateway_model_cost
```

校正后的导出花费为：

```text
aligned_spend = gateway_spend * model_factor
```

每个团队、用户和 Key 的校正金额只使用所属官方模型的系数。因此这些维度在同一模型内的原始费用占比保持不变，模型之间的费用占比按官方模型费用修正。

如果官方总费用大于 0，但某个模型的网关费用为 0，需要对应该模型有历史请求的网关行启用备用分摊基数：

1. Token 总量大于 0 时，按 `prompt_tokens + completion_tokens` 占比分摊。
2. Token 总量也为 0 时，按 `api_requests` 占比分摊。
3. Token 和请求数都为 0 时，本次对齐失败。

备用分摊只改变导出中的 Spend，请求数、成功失败数和 Token 数保持网关原值。非零网关费用的模型继续使用原始费用占比，不会因为其他模型的费用为 0 而改变分摊方式。

智谱的 `search-prime`、`web-reader` 等应用组件没有独立网关模型。对齐导出按这些组件在当前实例账单中的费用合计，以及其他官方模型的费用占比，将组件费用补入各模型目标金额，不输出组件独立行。组件费用大于 0 但没有任何模型费用时，本次对齐失败。

## 8. 日期口径

官方文件当前按北京时间自然日汇总，现有每日导出按 UTC 日期汇总。

第一版对齐导出只保证整个上传账单范围的总额与官方一致，不要求每天的小计与官方日报分别一致。

日期仍作为导出行的一部分，用来保留网关的日分布。两个模型各自使用整段账单的单一校正系数，因此不需要为了总额对齐而重新拆分 UTC 和北京时间边界。

上传账单中的所有日期必须落在导出选择范围内。Provider 不会为零费用自然日生成账单行，因此账单首日可以晚于导出首日，账单末日可以早于导出末日。账单日期超出导出范围时，本次导出失败。

如果以后要求每天的小计也分别等于官方日报，再单独处理时区和请求时间，不属于当前财务总额对齐需求。

## 9. 导出选项

现有 Export type 保持不变。导出弹窗新增费用口径选择：

```text
Gateway estimate
Official bill aligned
```

选择 `Official bill aligned` 后显示：

- DeepSeek 官方 CSV 上传。
- 智谱官方 XLSX 上传。
- 两份账单必须同时上传并合并为同一个 XLSX 导出文件。
- 是否删除零费用行。
- Spend 小数位数。
- 导出列选择。

按钮文字使用 `Export aligned XLSX`。

中文名称使用“官方账单对齐”。不使用“已对账”或“最终账单”，因为团队、用户和 Key 的金额仍包含比例分配。

## 10. 零费用行

当前按团队和模型导出的文件包含大量 `spend = 0` 行。

零费用行不能在费用对齐前删除，因为这些行可能获得校正金额，也可能是官方费用分配的基数。

正确顺序是：

1. 计算校正后的花费。
2. 按配置精度四舍五入。
3. 删除校正后花费为 0 的行。
4. 将四舍五入产生的分差调整到金额最大的行。

零费用行删除仅影响导出，不改变用量页面和数据库。

## 11. Spend 精度

- 后端计算始终保留高精度 `Decimal`。
- 导出默认保留两位小数。
- 小数位数可配置，第一版支持 0 到 6 位。
- 金额必须使用普通小数格式，禁止输出 `5.368e-05` 形式的科学计数法。
- 最终导出总花费与官方费用的差值不得超过 0.01 元。

## 12. 自定义导出列

导出表头由导出列定义生成，不再直接使用内部字段名。

第一版支持选择列和调整顺序，至少提供：

```text
Date
Team
Team ID
API Key
Key Alias
User
User ID
User Email
Model
Spend (CNY)
Flat Cost (CNY)
Prompt Tokens
Completion Tokens
Total Tokens
Requests
Successful Requests
Failed Requests
Cache Read Tokens
Cache Creation Tokens
```

提供两个预设：

- Finance default：Date、Team、Model、Spend。
- Full detail：当前导出的完整明细。

后续可以增加自定义表头文案。第一版先实现列选择、顺序和稳定的人类可读默认标题。

必需分组列仍参与后端计算，即使用户没有选择输出这些列。若没有选择 Spend，官方账单对齐模式不能导出。

## 13. API

现有 GET 导出接口保持不变：

```text
GET /{entity}/daily/activity/export
```

新增用于上传官方文件并返回导出结果的接口：

```text
POST /{entity}/daily/activity/export/official-bill-aligned
```

请求包含：

- 原导出筛选参数。
- `export_type`。
- `format=xlsx`。
- `deepseek_file`，DeepSeek CSV。
- `zhipu_file`，智谱 XLSX。
- 两份账单必须同时提供。
- `spend_decimals`。
- `omit_zero_spend`。
- 选中的导出列及顺序。

原有普通导出继续流式返回 CSV 或 JSON。对齐导出先在内存中完成两份账单解析、Provider 分别校正和分组合并，再生成 XLSX。

## 14. 校验和失败处理

出现以下情况时不生成文件：

- 文件缺少必需列。
- 官方金额或数量无法解析。
- 智谱账单没有匹配当前实例的配置标识。
- 官方模型无法映射到网关模型。
- 官方账单日期超出导出选择范围。
- 官方存在费用但网关没有对应花费。
- 选择 JSON 以外的未知格式。
- 用户没有导出权限。

上传文件需要限制大小和行数，所有解析错误返回明确行号。

## 15. 验收条件

- 普通 Gateway estimate 导出结果保持不变。
- 同时上传 DeepSeek CSV 和智谱 XLSX 后能够生成一个合并 XLSX。
- 智谱只保留当前实例 `apiKey` 标识对应的费用。
- 合并 XLSX 的 Spend 合计与两份官方费用合计相差不超过 0.01 元。
- DeepSeek 行只包含 `deepseek-flash` 和 `deepseek-v4-pro` 两个模型。
- 智谱行包含当前实例过滤后账单中出现的官方模型。
- 同一模型内，团队、用户和 Key 的花费份额保持网关原始比例。
- DeepSeek 的 `server-tool-search` 费用计入总额，但不产生独立导出行。
- 请求数、成功失败数和 Token 数不变。
- 零费用行在最终四舍五入后正确删除。
- Spend 不出现科学计数法，默认保留两位小数。
- 导出列可以选择、排序并输出稳定标题。
- 未映射模型、损坏文件和空范围均明确失败。
- 前端不选择官方账单时不会触发文件上传或费用校正。

## 16. 第一版实现范围

- 同时支持 DeepSeek CSV 和智谱 XLSX，并在一次请求中生成合并 XLSX。
- 仅新增导出模式，不修改主用量页面。
- 模型映射和账单标识使用 Provider 配置，不引入外部插件体系。
- 使用请求级上传，不长期保存原始官方文件。
- 不引入官方账单对账页面。
- 不修改预算和实时消费。

## 17. 后续扩展

- 保存官方文件哈希和标准化结果，支持财务审计和重复导出。
- 支持更多 Provider 的文件格式。
- 异常请求优先分配，减少团队、用户和 Key 的比例分摊误差。
- 提供持久化账单导入记录和导出运行记录。

## 18. 实施原则

这是一个财务对账功能，不修改实时计费。实现必须遵守以下原则：

- 官方账单提供控制总额。
- 网关数据提供团队、用户、Key 和日期的分摊基础。
- 不尝试推断或重写每条请求的真实缓存命中。
- 同一模型内的分摊比例保持网关原始比例。
- 所有金额计算使用 `Decimal`。
- 仅在最终序列化时按配置精度舍入。
- 普通导出和官方账单对齐导出共用列定义和序列化逻辑。
- 官方账单文件只在请求期间读取，不写入日志，不提交到仓库。

该功能把 Provider 账单数据引入成本导出路径，实施 PR 需要新增 ADR，说明为什么使用控制总额分摊，以及为什么不修改实时花费。

## 19. 代码位置

### 19.1 后端导出路由

主要文件：

```text
litellm/proxy/management_endpoints/daily_activity_routes.py
```

当前实现特点：

- `_register_export_route` 注册 `GET /{entity}/daily/activity/export`。
- `_stream_export_rows` 直接遍历 `ExportRow` 的 dataclass 字段生成 CSV 表头。
- Spend 使用原始浮点值输出，没有统一精度控制。
- 当前导出行没有列选择和零费用过滤选项。

需要增加：

- 普通导出支持 `spend_decimals`、`omit_zero_spend` 和 `columns`。
- 新增 `POST /{entity}/daily/activity/export/official-bill-aligned`。
- 新路由复用现有权限、实体范围和 `repository.export_rows`。
- 对齐导出一次接收两份 Provider 文件并只返回 XLSX。普通导出继续支持 CSV 和 JSON。

建议把表格化和流式输出拆成独立模块，避免继续扩大路由文件。

### 19.2 新 Provider 账单模块

建议新增：

```text
litellm/proxy/management_endpoints/official_bill_export.py
```

该模块负责：

- 解析 DeepSeek CSV。
- 解析智谱 XLSX。
- 标准化 Provider 账单。
- 过滤智谱账单的 `apiKey`。
- 映射官方模型。
- 计算模型校正系数。
- 归并和调整导出行。
- 处理金额舍入和零费用行。

不要让路由层直接包含 CSV、XLSX 解析和金额计算逻辑。

### 19.3 导出类型

主要文件：

```text
litellm/types/repositories/daily_activity.py
```

当前 `ExportType` 已包含：

```text
daily
daily_with_keys
daily_with_models
daily_with_users
```

保持这些值不变。官方账单对齐是费用口径，不是新的分组类型。

可以在此文件增加稳定列定义，例如：

```text
ExportColumn
```

列定义的内部值应与 `ExportRow` 字段一一对应，显示标题单独维护。

### 19.4 前端导出弹窗

主要文件：

```text
ui/litellm-dashboard/src/components/EntityUsageExport/EntityUsageExportModal.tsx
ui/litellm-dashboard/src/components/EntityUsageExport/types.ts
ui/litellm-dashboard/src/components/EntityUsageExport/ExportTypeSelector.tsx
ui/litellm-dashboard/src/app/(dashboard)/usage/_components/components/EntityUsage/entityFetchFns.ts
ui/litellm-dashboard/src/components/networking.tsx
```

需要增加：

- 费用来源选择。
- `Official bill aligned` 的 DeepSeek CSV 和智谱 XLSX 双文件上传。
- Spend 小数位数。
- 零费用行开关。
- 导出列选择。
- 对齐导出请求的 FormData 封装。

`ApiClient` 已支持 `rawBody`，可直接传递 FormData。建议在 `networking.tsx` 增加专用函数，例如：

```text
dailyActivityOfficialBillAlignedExportCall
```

不要让组件直接调用 `fetch`。

### 19.5 配置

主要文件：

```text
litellm/proxy/_types.py
```

`ConfigGeneralSettings` 负责校验 `general_settings`。新增冻结的 Pydantic 配置模型，并加入例如：

```yaml
general_settings:
  provider_bill_reconciliation:
    zhipu_billing_api_key: "provider-bill-identity"
    zhipu_model_aliases:
      glm-vision-main: "glm-5v-turbo"
```

要求：

- 该值不是模型调用密钥。
- 每个部署只配置自己的一个智谱账单 `apiKey`。
- 网关公开模型到实际 base model 的映射默认从当前 Router 自动读取。
- 自动映射存在歧义时，才通过 `zhipu_model_aliases` 显式覆盖。
- 不出现实例角色、内外网或其他实例映射。
- 未配置时，智谱对齐导出返回明确错误。
- DeepSeek 当前按上传文件本身过滤，不需要额外账单标识配置。

实际识别值不要提交到公开仓库，也不要在日志中输出完整值。

### 19.6 XLSX 依赖

当前 `pyproject.toml` 的 proxy 依赖中没有直接声明 XLSX 解析库。

建议在 proxy extras 中增加：

```text
openpyxl>=3.1.5,<4
```

使用 `load_workbook(..., read_only=True, data_only=True)` 读取智谱 XLSX。

读取前校验压缩包大小和解压后总大小，避免异常文件导致内存问题。

### 19.7 测试位置

后端可扩展：

```text
tests/unit/proxy/management_endpoints/test_daily_activity_routes.py
```

新增纯函数测试时建议：

```text
tests/unit/proxy/management_endpoints/test_official_bill_export.py
```

前端可扩展：

```text
ui/litellm-dashboard/src/components/EntityUsageExport/EntityUsageExportModal.test.tsx
ui/litellm-dashboard/src/components/networking.dailyActivity.test.ts
```

不要在测试或仓库中提交真实客户账单、实际账单 apiKey 或真实 API 调用密钥。使用结构相同、数值人造的 fixture。

## 20. 后端接口契约

### 20.1 普通导出

保留：

```text
GET /{entity}/daily/activity/export
```

新增可选查询参数：

```text
spend_decimals: int = 2
omit_zero_spend: bool = false
columns: list[ExportColumn] | null
```

兼容要求：

- 未传新参数时，除明确批准的新默认表头和小数精度外，行内容和分组不变。
- `omit_zero_spend` 默认关闭，避免普通运营导出丢失败请求和 Token。
- `spend_decimals` 默认 2。

### 20.2 官方账单对齐导出

新增：

```text
POST /{entity}/daily/activity/export/official-bill-aligned
```

使用 multipart form：

```text
deepseek_file: UploadFile
zhipu_file: UploadFile
export_type: ExportType
format: "xlsx"
spend_decimals: int = 2
omit_zero_spend: bool = true
columns: optional repeated field
```

实体和日期筛选继续复用现有 query dependency，例如团队 ID、用户 ID、start_date、end_date、timezone 等。

两份文件都必填。对齐导出文件中的 Spend 合计必须与两份官方控制总额之和一致。

## 21. 标准化账单契约

推荐冻结数据结构：

```text
NormalizedBillRow
  date: date
  provider: Literal["deepseek", "zhipu"]
  model: str | None
  quantity: Decimal
  cost: Decimal
  billing_type: str

NormalizedBill
  provider
  start_date
  end_date
  currency
  rows: tuple[NormalizedBillRow, ...]
  total_cost: Decimal
```

Provider 解析完成后再计算 total，解析器不要各自返回一套拼接后的聚合结构。

### 21.1 DeepSeek 解析

- 使用 Python 标准库 `csv`。
- 必需列：

```text
start_time_iso
end_time_iso
model
name
api_key_name
type
price
amount
```

- 使用 `start_time_iso` 的日期部分作为 `date`。
- `price` 或 `amount` 为空时按零处理，但缺失必需列直接失败。
- `request_count` 不产生费用行。
- 有 `price` 和 `amount` 时费用为两者的 `Decimal` 乘积。
- `model` 为空且 `type=function_call`、`name=server-tool-search` 时标记为 provider tool cost。
- DeepSeek 的 provider tool cost 不生成导出模型行。

### 21.2 智谱解析

- 查找包含必需表头的工作表，优先名称 `Cost Details`。
- 使用 `apiKey` 精确匹配当前部署配置的 `zhipu_billing_api_key`。
- 其他 `apiKey` 行忽略。
- 必需列：

```text
账期(自然日)
apiKey
模型编码（推理专用）
总消费金额（结算金额加总）
应付金额
已付款金额
币种
结算状态（SUCCESS：已结算，WAIT：待结算）
```

- 第一版仅接受 `CNY`。
- 第一版要求总消费、应付和已付款具有相同金额。出现赠金或抵扣时拒绝导入，避免选错财务口径。
- 所有行必须已结算。状态接受 `SUCCESS`、`已结算`、`SUCCESS：已结算` 和 `已结算（SUCCESS）`，并忽略大小写与空白。
- `WAIT` 和 `待结算` 仍然拒绝导入。
- `模型编码（推理专用）`作为官方模型名。
- 忽略 `请求次数 (仅API)` 对费用计算的直接影响，只可用于诊断日志。

## 22. 模型归并

### 22.1 DeepSeek

目标模型固定为：

```text
deepseek-flash
deepseek-v4-pro
```

全部别名按官方文档和部署配置映射。无法归并的非零费用行直接失败。

### 22.2 智谱

以官方账单中产品类型为 `模型推理` 的模型集合为准。当前样例包括：

```text
glm-5.2
glm-5.3
glm-5.3-flash
glm-5v-turbo
```

不要硬编码模型数量。网关值去掉已知 Provider 前缀后匹配官方模型。

## 23. 对齐算法

输入：

- 经过权限和日期范围筛选的 `ExportRow` 集合。
- 经过 Provider 和身份过滤的 `NormalizedBill`。

步骤：

1. 将导出行按 Provider 模型归并规则映射到官方模型。
2. 丢弃不属于当前 Provider 账单的模型行。
3. 对每个官方模型分别汇总网关原始 Spend。
4. 将 DeepSeek 无模型工具费用和智谱应用组件费用按模型官方费用占比补入模型目标金额。
5. 计算每个模型的 `official_target / gateway_spend`。
6. 将同一导出分组中的多个网关模型别名先归并，再应用对应系数。
7. 对核算后的分组行按配置精度舍入。
8. 删除舍入后 Spend 为零的行。
9. 计算舍入差额，将差额加到 Spend 最大的行。

导出分组键仍由原始 `ExportType` 决定。模型对齐不能改变按团队、Key 或用户导出的分组语义。

## 24. 金额规则

- 内部使用 `Decimal`，禁止使用二进制浮点做对账。
- 默认精度 2 位，范围 0 到 6。
- 舍入模式使用 `ROUND_HALF_UP`。
- CSV 使用固定小数格式。
- 禁止输出科学计数法。
- 删除零行后重新计算总差额。
- 分差调整到 Spend 最大的行。
- 如果全部导出行都是零，但官方费用大于零，返回错误。

## 25. 导出列定义

建立一张稳定的列注册表。建议内部值和默认标题如下：

| 内部值 | 默认标题 |
| --- | --- |
| `date` | Date |
| `entity_id` | Team ID |
| `entity_alias` | Team |
| `api_key` | API Key |
| `key_alias` | Key Alias |
| `user_id` | User ID |
| `user_email` | User Email |
| `model` | Model |
| `spend` | Spend (CNY) |
| `flat_cost` | Flat Cost (CNY) |
| `prompt_tokens` | Prompt Tokens |
| `completion_tokens` | Completion Tokens |
| `total_tokens` | Total Tokens |
| `api_requests` | Requests |
| `successful_requests` | Successful Requests |
| `failed_requests` | Failed Requests |
| `cache_read_input_tokens` | Cache Read Tokens |
| `cache_creation_input_tokens` | Cache Creation Tokens |

注意 `total_tokens` 当前不是 `ExportRow` 字段，需要序列化时由 Prompt 加 Completion 派生，或在导出 DTO 中增加稳定派生字段。

第一版：

- 用户选择要输出的列。
- 输出顺序按注册表顺序，暂不实现拖拽排序。
- 表头显示默认标题。
- 内部仍计算所有必需字段。

预设：

```text
Finance default:
Date, Team, Model, Spend (CNY)

Full detail:
全部列
```

## 26. 前端交互

导出弹窗流程：

1. 用户选择现有 Export type。
2. 用户选择 `Spend source`。
3. Gateway estimate 显示现有选项。
4. Official bill aligned 额外显示 DeepSeek CSV、智谱 XLSX、零费用开关和列选择。
5. 未同时选择两份账单时禁用导出。
6. 文件扩展名不匹配时在客户端提示。
7. 导出期间显示 loading。
8. 后端错误原样显示为 toast，不回显账单内容。

文案：

```text
Official bill aligned
Align spend to the uploaded provider bill
```

按钮：

```text
Export aligned XLSX
```

## 27. 安全和资源限制

- 沿用现有导出鉴权与实体范围。
- 上传文件大小上限建议 10 MB。
- 智谱 XLSX 解压后总大小上限建议 50 MB。
- 最大数据行数建议 100000。
- 不持久化原始账单文件。
- 不记录账单内容。
- 日志只记录 Provider、行数、总费用和错误行号，不记录 apiKey 标识完整值。
- 文本单元格继续使用公式注入保护，金额和计数使用 Excel 数值类型。
- 错误信息不得包含真实 API Key 或账单明细。

## 28. 测试清单

### 28.1 纯函数测试

- DeepSeek 高峰和闲时多价格行正确求和。
- `request_count` 不产生费用。
- `server-tool-search` 计入总额但不输出模型行。
- DeepSeek 所有模型别名正确归并。
- 智谱账单按配置 `apiKey` 过滤。
- 其他 `apiKey` 行被忽略。
- 智谱多个模型分别计算系数。
- 无匹配 `apiKey` 时失败。
- 模型未映射时失败。
- 官方账单日期超出导出范围时失败，零费用自然日缺少账单行时允许导出。

### 28.2 对齐测试

- 每个模型校正后的合计等于官方目标。
- 导出总 Spend 与官方控制总额一致到配置精度。
- 同一模型内团队、用户和 Key 原始占比不变。
- 零 Spend 行在最终舍入后删除。
- 舍入分差加到最大金额行。
- 输出不出现科学计数法。
- 非当前 Provider 的行不出现在账单对齐结果中。

### 28.3 路由测试

- 普通导出未传新参数时兼容现有行为。
- 对齐导出要求同时上传两份文件。
- 普通用户和团队管理员沿用现有权限。
- 大文件、损坏 XLSX、缺列 CSV、空文件均明确失败。
- `omit_zero_spend` 和 `spend_decimals` 正确传递。
- 选中的列和标题正确。

### 28.4 前端测试

- Gateway estimate 流程不显示上传控件。
- Official bill aligned 流程显示 DeepSeek CSV 和智谱 XLSX 上传。
- 未同时选择两份文件时不能提交。
- 导出请求携带正确 FormData。
- 列选择、零费用开关和精度正确发送。
- 后端错误显示给用户。

### 28.5 端到端验收

使用人造账单文件和已构造的团队、用户、Key 数据：

- 下载 XLSX。
- 解析下载工作簿。
- Sum Spend 与两份官方总额之和一致到两位小数。
- 同一模型内团队、用户和 Key 的份额保持预期。
- 请求数和 Token 不变。

## 29. 实施顺序

1. 新增 ADR。
2. 定义导出列和格式化选项。
3. 重构现有 CSV 序列化，支持列选择、精度和零行过滤。
4. 增加普通导出的兼容测试。
5. 实现标准化账单类型和两个 Provider 解析器。
6. 实现模型归并、费用系数和舍入逻辑。
7. 新增后端对齐导出路由。
8. 增加配置模型和校验。
9. 增加前端费用来源、上传、列选择和精度控件。
10. 完成单元、集成和前端测试。
11. 运行 full-diff 相关检查。
12. 启动真实 proxy 做端到端导出验收。

## 30. 完成定义

- 普通导出兼容。
- DeepSeek CSV 和智谱 XLSX 能同时上传并生成一个官方账单对齐 XLSX。
- 两个 Provider 的对齐总额之和满足到分一致。
- 智谱只使用当前 LiteLLM 配置的 `apiKey` 行。
- 模型内分摊比例稳定。
- 不修改原始 SpendLogs、每日汇总、预算和限流。
- 请求数、成功失败数和 Token 不因费用调整改变。
- 零费用行、两位小数和列选择符合本规格。
- 新 ADR 和测试齐备。
- 不存在真实账单、识别值或密钥进入仓库。
