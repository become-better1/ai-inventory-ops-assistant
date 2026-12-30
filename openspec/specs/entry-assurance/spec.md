# entry-assurance Specification

## Purpose

让用户在需要时核查助手实际返回的指导与数据范围，帮助维护者发现未触发、错误触发和过度读取。日常使用时不增加解释负担或保存原始对话。

回归入口：`python -m unittest test_entry_audit test_entry_benchmark test_entry_replay`。

## Requirements

### Requirement: 最小调用记录
系统 SHALL 在第一阶段通过独立本地审计为可观测调用记录结果（含 schema_rejected）、耗时、实际返回模块版本、领域和扩展原因类别，在现有工具响应顶层元数据 _meta 中可选返回 trace_id 且不新增 MCP 工具，并限制访问与保留期。

#### Scenario: 部分失败
- **WHEN** 指导已返回但库存超时
- **THEN** 两部分分开标记，日志不含聊天、业务原文、密钥或内部推理

#### Scenario: 到期
- **WHEN** 记录到达保留期限
- **THEN** 清理到期记录，解释时说明无法核对

#### Scenario: 顶层编号与协议校验拒绝
- **WHEN** 第一阶段工具调用成功或在 MCP 边界触发参数校验拒绝
- **THEN** 成功响应可在顶层元数据 _meta 中返回可选 trace_id 且不新增 MCP 工具，边界校验拒绝记为 schema_rejected 并与 no_call、unknown 分开

### Requirement: 按需解释
系统 SHALL 在第一阶段仅提供按 trace_id 的离线本地检查，在第二阶段提供受可信配置上限约束的只读 explain_trace 工具，且只依据可可靠绑定的证据解释建议。

#### Scenario: 询问依据
- **WHEN** 只有服务器解析记录，没有正文返回凭据
- **THEN** 区分已解析、已返回和无法判断是否采用，不补查冒充历史调用

#### Scenario: 无法绑定调用主体时拒绝
- **WHEN** explain_trace 收到的 trace_id 无法可靠绑定到当前调用主体或会话，或请求超出可信配置上限
- **THEN** 直接拒绝请求，不泄露编号是否存在或返回审计明细

### Requirement: 已选应用的日常验收
系统 SHALL 在用户已选择生活助手 MCP 且未指定具体工具时，按工具选择、必要事实核实、回答质量和写入保护评估结果。

#### Scenario: 需要当前记录
- **WHEN** 用户询问当前有效的个人流程
- **THEN** 验收需核对查询证据，只有回答与记忆一致时不能认定已核实

#### Scenario: 未选择应用
- **WHEN** 通用聊天没有自动选择生活助手
- **THEN** 单独记录自动调用表现，不据此判定已选应用的日常验收失败

### Requirement: 独立验收
开展可选的自动调用对照时，系统 SHALL 用 9 题 27 次独立用例清单（常规 8 题关闭记忆，另设隔离预置过期回家流程独立冲突组）统计正负例、抗过期记忆命中、指导与数据核实、重复读取及回答质量，并区分 schema_rejected、no_call 与 unknown。

#### Scenario: 无调用
- **WHEN** 独立确认应调用的首轮未触发
- **THEN** 计为漏触发，不能从服务端样本中删除

#### Scenario: 证据缺失
- **WHEN** 日志异常或并发导致关联不唯一
- **THEN** 单列未知，不算成功或断言未调用

#### Scenario: 冲突组与校验拒绝分列
- **WHEN** 执行 9 题 27 次验收且出现边界校验拒绝或冲突组预置过期记忆场景
- **THEN** 将 schema_rejected、no_call、unknown 分别计数，并在独立冲突组验证优先核实最新有效流程而非过期记忆
