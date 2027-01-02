# AI 个人生活助手

**AI 工程实践作品：把自然语言操作接入结构化工具，并完成数据一致性控制、测试、云端部署与备份恢复。**


这是覆盖消费与物品管理、行为准则和日常阶段安排的单用户自托管项目。用户通过 ChatGPT 表达意图，模型调用 MCP 工具，Python 服务校验参数并更新 SQLite。

例如用户说“我在家，无聊想看手机”，助手先确认处于哪个阶段，再根据用户预先制定的安排提醒；不会仅凭钟点推断已经完成某一步。

本项目展示 AI 工具集成与服务运维能力。

[统一入口、关联证据、主动提醒和停用方法](docs/life-entry.md)

## 已完成的工程成果

| 能力 | 实现及证据 |
| --- | --- |
| AI 工具接入 | 50 个 stdio MCP 工具（关闭新入口后 47 个）；严格参数模型、结构化结果和工具权限提示 |
| 数据可靠性 | 请求幂等、可靠订单身份去重、乐观版本校验、事务写入、操作撤销 |
| 业务闭环 | 购买、已有物品、库存、部分退货、金额修正、房间、消费准则、消费汇总 |
| 测试 | 258 项业务／协议测试 + 11 项独立结构场景检查；含真实 MCP 子进程 |
| 行为提醒 | 流程与适用星期、阶段优先、三值匹配、缺阶段先询问、启停与对话维护 |
| 批量与迁移 | 内存预览、原子执行／撤销、过期与状态变化检查，结构版本 v1 / v2 / v3 → v4 的显式备份迁移 |
| 服务部署 | Ubuntu 24.04 / Python 3.12 上通过测试，使用 systemd 托管隧道与 MCP 子进程 |
| 运行维护 | 健康与就绪检查、异常退出重启、开机自启、一致性备份和离线恢复 |

[每日健康摘要](docs/health-daily.md)支持独立授权读取睡眠总分钟、步数和步行跑步距离，供成长与行为复盘使用。

2027-01-02，正式版支持在明确授权后查看 Mac 和 iPhone 的每日屏幕时间摘要，用于成长目标、个人案例与行为复盘。前台活动为估算，缺测不计零。参见[采集与自动同步](docs/screen-time.md)及[验收与发布记录](docs/verification.md#屏幕时间验收与发布)。

2026-12-30，个人案例功能随 `e9044f8` 上线。先选生活助手，再自然提问，无需指定工具。测试版在三个独立对话中自主引用了相关片段，正式版只读复测确认能发起查询且未返回测试数据。详见[个人案例验收与发布](docs/verification.md#个人案例验收与发布)。

2026-12-30，正式版 `df66951` 调整了复盘指导的加载方式。测试版 3 次、正式版 1 次真实对话均只加载一次指导。详见[复盘去重验收与发布记录](docs/verification.md#复盘指导去重)。

2026-12-29，四阶段功能随 `b0061a7` 发布到正式环境。测试版使用独立虚构数据完成七组真实对话，正式版在未指定应用的情况下完成一次只读复盘。详见[四阶段发布与验证记录](docs/verification.md)。尚未进行负载测试、整机重启演练或生产 SLA 评估。

## OpenSpec 开发导航

[项目配置](openspec/config.yaml) · [正式规格](openspec/specs/) · [变更记录](openspec/changes/) · [协作说明](AGENTS.md)

[自适应助手](openspec/changes/archive/2026-12-30-add-adaptive-assistant/tasks.md)的正式规格包括[按需指导](openspec/specs/ai-guidance/spec.md)、[个人上下文与授权](openspec/specs/personal-context/spec.md)和[反馈复盘](openspec/specs/adaptive-reflection/spec.md)。[服务职责重构](openspec/changes/archive/2026-12-30-refactor-service-boundaries/tasks.md)将事务与消费汇总拆分到独立模块，保留原有接口与数据结构。

个人案例的[变更记录](openspec/changes/archive/2026-12-30-add-personal-cases/tasks.md)已归档。保存、跨场景查询和停用的行为见[个人关联正式规格](openspec/specs/personal-associations/spec.md#requirement-多主题个人案例)。

生活助手默认入口的[四阶段实施清单](openspec/changes/archive/2026-12-30-make-life-assistant-default-entry/tasks.md)已归档。相关规格包括[统一入口](openspec/specs/life-entry/spec.md)、[个人关联](openspec/specs/personal-associations/spec.md)、[主动介入](openspec/specs/life-intervention/spec.md)、[入口验收](openspec/specs/entry-assurance/spec.md)、[工具调用](openspec/specs/mcp-interface/spec.md)。真实客户端抽测及证据限制见[发布验收记录](docs/verification.md)。

正式规格记录当前关键行为，每份列出对应的测试模块。库存、订单、退货、消费汇总与房间归类共用写入保护；行为计划先在隔离副本预览，再确认执行。修改前对照相关规格和测试，完成后运行 `openspec validate --all --strict`。

## 选择 MCP 后自然对话

日常使用时，先在 ChatGPT 里选择 **AI 个人生活助手**，再直接提问，例如“根据已存目标和最近记录，要降难度吗？”无需指定工具名。验收关注助手能否选对工具、核实必要记录并遵守写入限制。普通聊天能否自动选中应用仅作优化观察。详见[日常验收标准](docs/life-entry.md#日常验收)和[个人账号抽测](docs/verification.md#个人账号抽测)。

ChatGPT 管理连续对话，Python 按授权核实长期记录。复杂问题可通过 `get_life_guidance` 加载相关指导，简单记账仍直达原工具。共享隧道无法可靠绑定会话时，统一入口只提供通用方法，个人记录由已有授权工具查询。详见[客户端配置与验收手册](docs/entry.md)。

## 按需指导与个人记忆（SQLite v4）

[个人案例](docs/adaptive.md#个人案例)把一次经历拆成多个主题片段，长期保存原述、个人观点与 AI 分析，按需跨场景参考。

[使用说明](docs/adaptive.md)覆盖分层 Instructions、跨领域查询、纠错和反馈。部署时须完整安装 `instructions/`。本次正式库已是 v4，无需迁移。旧版数据库请参阅[离线升级说明](docs/deployment.md)。

## 持续成长目标（自 v3 起）

助手的长期方向是帮助用户接纳真实状态，解决现实问题，逐步提升能力和改善生活。当前版本可以按用户确认的阶段提醒行动。用户可以跨天练习一个成长目标，分别观察行动、实际效果和整体生活变化。

[产品说明与使用示例](docs/growth-goals.md) · [OpenSpec 提案](openspec/changes/archive/2026-12-28-add-continuous-growth-goals/proposal.md) · [实施清单](openspec/changes/archive/2026-12-28-add-continuous-growth-goals/tasks.md)

六个成长工具支持目标调整、实践记录和对话中的周期复盘。发布流程见 [Workbench CLI 与部署 Skill](docs/workbench-cli.md)。

## 三分钟了解

```mermaid
flowchart TD
    User[用户：自然语言意图] --> ChatGPT[ChatGPT：理解意图与确认范围]
    ChatGPT --> Tunnel[OpenAI 安全隧道：远程访问控制]
    Tunnel --> MCP[Python MCP：严格参数与结构化输出]
    MCP --> Service[业务服务：事务、幂等、版本校验]
    Service --> SQLite[(SQLite)]
    Systemd[systemd：进程托管] -.-> Tunnel
    Timer[每日备份定时器] --> Backup[一致性快照与校验清单]
    SQLite --> Backup
```

**一次典型流程：**

1. “买了两把演示雨伞，共 60 元”：新增购买记录和两把库存。
2. “退掉其中一把”：根据已知购买金额与数量同步调整库存和净支出。普通清理建议本身不扣减库存或金额。
3. 同一请求重试：命中幂等记录，避免库存重复增加。

日常购买未提供金额时允许保存未知金额，不主动反复追问。

## 本地快速演示

不需要 ChatGPT 账号、运行密钥或云服务器即可运行本地业务演示。

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe portfolio_demo.py
```

Linux / macOS：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python portfolio_demo.py
```

演示只创建临时数据库，包含虚构物品，退出后自动清理。会输出购买、请求重试、金额修正、退货、撤销、虚构阶段流程的批量导入、阶段确认、星期调整和备份验证结果。所有演示安排均为专门构造的样例。

## 运行测试

在已安装依赖的 Python 环境中运行：

```bash
python -m unittest discover -q
python verify_local.py
```

启动独立 stdio MCP 服务：

```bash
python mcp_server.py --db data/demo.sqlite3
```

该命令等待 MCP 客户端通过标准输入输出通信，不会打开网页。远程接入需另外配置安全隧道及对应访问权限。

## 设计取舍

- **AI 负责理解，工具负责事实写入**：工具不执行任意 SQL 或任意文件操作；模型不能通过额外参数覆盖数据库路径。
- **单用户 + SQLite**：降低部署和维护成本，适合个人低并发场景；尚不适合直接作为多用户高并发服务。
- **未知值保留未知**：未提供金额不填成 0，消费统计保留不完整性提示。
- **撤销检查版本**：已有后续修改时保守拒绝，避免撤销覆盖更新的数据。
- **备份先验证再恢复**：SHA256、数据库完整性、结构兼容性检查与维护锁共同限制错误恢复。

## 阅读路线

- [行为准则与阶段提醒](docs/behavior-rules.md)
- [持续成长目标](docs/growth-goals.md)
- [可靠性设计与测试证据](docs/reliability.md)
- [Linux 部署与维护](docs/deployment.md)
- [Workbench CLI 安装、OAuth 认证和自动化发布](docs/workbench-cli.md)
- [演示视频脚本](docs/demo-script.md)
- [公开发布检查与项目边界](docs/publication.md)

## 主要代码

| 文件 | 职责 |
| --- | --- |
| `mcp_server.py` | MCP 工具、参数校验、预览确认与结构化错误 |
| `life_entry.py` / `entry_audit.py` | 只读指导、调用凭据与按权限解释 |
| `life_associations.py` / `life_intervention.py` | 关联证据、偏好优先级、提醒去重与缺口草案 |
| `entry_benchmark.py` / `test_entry_replay.py` | 真实对话计分与隔离协议回放 |
| `growth.py` / `growth_protocol.py` | 目标版本、实践证据、提示资格、复盘统计与成长工具参数 |
| `service.py` / `orders.py` | 业务入口、购买、退货与订单去重 |
| `transactions.py` | 写锁、幂等、完整性校验、快照与撤销，供计划模拟复用写入器 |
| `spending.py` | 按币种计算消费净额与数据完整性 |
| `rooms.py` / `quantities.py` / `rules.py` | 房间与批量操作、数量纠错、消费准则 |
| `database.py` / `schema.sql` / `migrations/` | 显式结构迁移、约束及历史校验 |
| `behaviors.py` / `behavior_matching.py` | 流程维护、三值匹配与阶段确认保护 |
| `behavior_plans.py` / `behavior_protocol.py` | 封闭计划动作、批量事务与严格嵌套输入 |
| `query_paging.py` | 签名分页游标、筛选绑定和结果变更检测 |
| `maintenance.py` / `file_lock.py` | 一致性备份、离线恢复与跨平台锁 |
| `portfolio_demo.py` | 可复现的虚构数据演示 |
| `test_*.py` | 隔离数据库的业务及协议测试 |



当前阶段、已完成事项和当日例外仅保留在本次聊天；长期适用星期通过流程配置维护。普通自然语言同义关系仍需模型结合原文理解，三值匹配不会把未知信息当作否定。公开版本不含个人作息、正式数据库或实际服务器配置。
