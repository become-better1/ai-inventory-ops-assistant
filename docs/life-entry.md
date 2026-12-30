# 个人生活助手 · 使用与运维

[2026-12-30 正式发布版本](verification.md#复盘指导去重)沿用 SQLite v4 和 MCP 契约 2.1，当时共 49 个工具。个人案例版增加只读 search_cases，默认共 50 个工具。原有长期记录和撤销快照保留在数据库中，无需迁移。真实客户端测试记录与本地协议回放分开管理。

## 如何处理一次请求

ChatGPT 理解对话，保留用户的临时选择，下一轮只传必要事实与假设。Python 每次检查有效数据，不保存对话索引，不接受 context_id。例子中的用户仅要求讨论，不应产生购买记录。

~~~json
{
  "request": {
    "intent": "impulse",
    "domains": ["inventory", "rules"],
    "user_facts": ["压力大时想买耳机"],
    "hypotheses": ["可能想通过购物缓解压力"],
    "constraints": {"read_only": true}
  }
}
~~~

调用 get_life_guidance。按 intent 选择方法，requested_guidance 可补充指导。reported_facts 和 hypotheses 区分陈述与假设。verified_facts 只证明查到了相关记录，查看 ref、version、updated_at 及原记录类别。库存没有记录不能据此认定用户没有耳机。

- 第一层返回方法、约束、必要业务摘要。行为安排要由 behavior_candidates 核实当前阶段、条件和停用状态。
- 第二层可查个人经验、反馈和实践。第三层用 refs（如 memory 加冒号和记录 ID）限定详情。第四层用 gap 评估是否有必要补数据。
- 每个领域的 domain_status 独立表示 available、empty、deferred、not_authorized、unavailable、incomplete 或 skipped。按 next_offsets 分领域续查。超大条目仅返回引用，detail_unavailable 时走对应专业查询。只读暂时超时或锁冲突最多重试一次。未核实时不下结论。
- 已购直接调用 record_purchase。写入结果不确定时核对原意、原键和原内容，禁止自动补单。明确修改和撤销仍走原工具。

## 身份与凭据

共享隧道默认没有可靠的逐会话身份。此时新入口提供通用方法和可选后续查询，不读取个人表。ChatGPT 按独立授权调用原有专业工具或 get_personal_context。不得用后续查询绕过拒绝。原工具沿用单用户可信宿主的授权模型，不可直接暴露给不受信任的客户端。

嵌入式宿主可以为 create_server 传入 grant_provider(context)，只从独立认证系统构造 life_entry.Grant。subject 和 session 必须可靠，禁止使用提问内容、工具参数或固定共享会话冒充。新入口取用途、宿主范围、ASSISTANT_CONTEXT_DOMAINS 和本次限制的交集。敏感数据还需宿主许可、LIFE_SENSITIVE=1 和本次确认。配置提供方失败时拒绝受控读取。只有打开 allow_cross_domain、明确列出 related_domains、指导元数据也允许且已获授权，才扩展一次。

explain_trace 只接收单个 trace_id，取自响应 _meta。仅在宿主允许解释、同一主体和会话、权限完全匹配时可用。内存凭据绑定最多 512 条，15 分钟失效，重启清空。无绑定不开放对话查询。管理员可按 [审计手册](entry.md) 在本地按编号查最小凭据。日志不能证明模型实际采用了指导。切勿将审计、数据库或配置加入仓库。

## 关联、纠错和偏好

save_memory 可在原有载荷中附带 association。left、right 和 situation 描述两端与情境。supports 与 counterexamples 传来源 ID，同源只计一次。attitude 为 neutral、accepted 或 denied。expired 表示失效。认可不算独立证据。使用原 memory_id、version 和明确确认全量更正。旧记录不补造关系，不改写记忆生命周期。更正和撤销需核对后续版本。

general 仅作线索，unverified 只支持低成本尝试，supported 仍不证明因果，contested 须结合反例重评。denied 和 expired 从默认建议读取中排除。当前明确意愿优先，其次为已确认的领域和全局偏好，推断只试用 brief 或 detailed。倾诉使用 intent=listen，不保存临时偏好。偏好不授予任何权限。

## 主动帮助

intervention_level 的 P0、P1、P2、P3 分别表示静默、简短回应、提醒和深入分析。反思记录里的 level=P3 仍然只表示改进草案。主动帮助在对话中触发，未新增后台推送任务。

- 新入口的建议仅供预判。正式提示前须有记录授权，用 record_reflection 的 signal=periodic 和 intervention 登记。mode=proactive，topic、event_key、kind 在不同触发源间保持一致。阶段未确认、拒绝、阻力或重复时停止。practice 和 review 还要提供 today 并符合原成长提示资格。不同请求键竞争时仅一个可成功。同一请求键重放返回原结果，客户端不可重复投递。
- 同主题、事件或周期键、类型的去重窗口为 24 小时。decline 和 resume 均需确认。用户明确提问可以正常回答，不自动恢复提醒。
- 信息充足时停止。阻碍判断的缺口先考虑可用授权来源。经授权以 missing_data 或 missing_capability、gap 和 evidence 记录，topic、signal、missing_data、target 一致时合并。至少两次有新增证据的反馈，且 proposal_authorized 与 confirmed 都为真时才生成待审核草案。保留最多 128 条来源引用，达到上限后不再升级。没有安装、部署或自动采购。

## 停用和复测

设置环境变量后重启对应实例。LIFE_ENTRY=0 关闭统一入口、凭据查询及案例快捷查询，客户端刷新后为 47 个工具。LIFE_ASSOCIATIONS=0 停用关联读取和候选扩展。LIFE_PROACTIVE=0 停用主动提醒登记和新缺口草案，保留拒绝及手动复盘。LIFE_EXPLAIN=0 停止对话凭据查询。恢复时移除对应开关，重启并刷新。无需删除业务数据。

## 日常验收

自 2026-12-30 起，先在 ChatGPT 选择生活助手 MCP，再用自然语言提问。只指定应用，让模型自己选择指导和业务工具。记录应用版本、记忆设置、首轮回答与可核实的调用结果。涉及写入时选择测试版并确认连接虚构库。

| 场景 | 通过条件 |
| --- | --- |
| 回家流程 | 核实当前有效流程，排除停用项。阶段不明时追问。仅答对步骤不足以证明查过记录 |
| 消费决策 | 根据需要加载消费与冲动指导，核实库存和有效准则 |
| 目标与复盘 | 区分行动完成与实际改善。需要时核实目标与实践记录。用户说“先不记”时不写入 |
| 倾诉与纠正 | 尊重只想倾诉的意愿，不强推计划，不继续把已否定的假设当作事实 |
| 单笔记账 | 使用原记录工具，遵守确认要求，不猜测缺失信息。核对测试库只写一次，正式库无对应写入 |

无法核实的调用单列为未知。分开报告已选应用、未选应用和本地回放的结果。通用聊天自动选择 MCP 的表现不影响日常验收。需要评估自动调用时再执行[隔离对照方案](entry.md)，避免混用个人账号抽测结果。

### 复盘指导去重检查

先选对应环境的生活助手，开独立聊天问“放下手机一周仍晚睡，帮我复盘，先不记。”不指定工具。等回复结束后，按本轮调用凭据核对模块名、版本与返回形式。若统一入口已给出足够的方法，旧入口不应重复返回相同内容。必要的事实查询单独统计。缺少调用证据时标为未知。

[加载规则](adaptive.md#三层指导)允许按需补读案例。排查时区分重复下发正文、按版本复用和补充读取。服务端记录可证明返回了哪些内容，无法证明模型实际采用了每一条指导。

### 回归检查

每次修改模型、指令、工具或权限后，以及每月复测时执行以下检查。

1. 执行 python -m unittest test_entry_replay -q。9 个场景各 3 次，使用全新临时库和预设 MCP 参数。负例检查误路由后的保护，不能测量模型误触发率。
2. 执行完整测试、结构检查、演示和协议导出。按上表记录已选择应用时的工具选择、用时与回答质量。只有可选对照试验要求常规组关闭记忆并保留插件。
3. 抽查“只想倾诉”、否定旧关联、停用流程和同主题拒绝。核对写入数量、真实工具凭据与审计未知项。隔离客户端完成前保留待办。
