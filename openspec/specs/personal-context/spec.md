# personal-context Specification

## Purpose

在用户授权和服务端许可的范围内查询个人记录，区分已确认的信息与待验证的推测。修正时检查记录版本，保留可撤销的历史，并单独保护敏感信息。

## Requirements

### Requirement: 授权查询
系统 SHALL 区分假设与确认信息并保留可撤销的修正记录。

#### Scenario: 查询未授权领域
- **WHEN** 查询未授权领域
- **THEN** 拒绝读取

### Requirement: 按授权查看屏幕使用摘要
系统 SHALL 仅在获准读取记忆并明确确认屏幕时间访问时，按日期和设备返回独立的前台时长观察，区分手工核对值、估算和未知。

#### Scenario: 复盘晚睡
- **WHEN** 用户允许参考屏幕时间
- **THEN** 按设备展示日期、前台总秒数、23 点后秒数和质量提示，官方核对值只适用于对应日期，不能据此自动判定睡眠或目标达成

#### Scenario: 缺失或拒绝
- **WHEN** 数据缺失或未获权限
- **THEN** 缺失不报告为零，拒绝未授权访问，不修改目标、案例或复盘记录

#### Scenario: 重试或修正
- **WHEN** 桌面端重复投递、补传或上传非法字段
- **THEN** 相同数据不产生新版本，修正保留旧版，非法批次整体拒绝，不接收应用流水

### Requirement: 独立授权读取每日健康摘要
系统 SHALL 在用户明确授权健康摘要且允许读取记忆时，按东八区日期提供睡眠总分钟、步数与步行跑步距离米数，和屏幕时间、普通记忆及个人案例隔离。

#### Scenario: 跨夜与重复导出
- **WHEN** 已结束的睡眠跨过午夜，且相同汇总被重复导出
- **THEN** 睡眠按醒来日计一次，活动按活动日统计，标明当天未结束，缺项不作零处理

#### Scenario: 复盘与权限
- **WHEN** 仅允许查屏幕时间，或未明确确认读取健康摘要
- **THEN** 不查询健康数据，不自动修改成长目标、案例或复盘，不作医学诊断

#### Scenario: 数据异常与重试
- **WHEN** 出现未允许字段、冲突、更新丢失已有指标或重复投递
- **THEN** 拒绝异常批次并保留旧记录，相同摘要不增加版本，修正可按版本回退

## Regression tests

`python -m unittest test_adaptive test_migrations test_life_integration`

`python -m unittest -q test_mcp.MCPChecks.test_screen_summary_scope test_mcp.MCPChecks.test_screen_invalid_batch`

`python -m unittest -q test_mcp.MCPChecks.test_health_scope test_mcp.MCPChecks.test_health_batch_rollback`

在 `clients/mac` 目录运行 `python3 -m unittest -q test_sync_health`。
