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

## Regression tests

`python -m unittest test_adaptive test_migrations test_life_integration`

`python -m unittest -q test_mcp.MCPChecks.test_screen_summary_scope test_mcp.MCPChecks.test_screen_invalid_batch`
