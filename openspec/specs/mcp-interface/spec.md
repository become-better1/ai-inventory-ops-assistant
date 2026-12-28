# 工具调用 Specification

## Purpose

通过严格参数模型保护业务接口。

回归入口：`python -m unittest test_mcp test_behavior_mcp`。

## Requirements

### Requirement: 参数越界
系统 SHALL 在调用携带未声明的数据库路径或额外字段时，拒绝输入且不执行写入。

#### Scenario: 参数越界的处理结果
- **WHEN** 调用携带未声明的数据库路径或额外字段
- **THEN** 拒绝输入且不执行写入

### Requirement: 工具发现
系统 SHALL 在客户端通过 stdio 请求工具列表时，提供参数结构与工具权限提示。

#### Scenario: 工具发现的处理结果
- **WHEN** 客户端通过 stdio 请求工具列表
- **THEN** 提供参数结构与工具权限提示
