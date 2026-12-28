# Proposal

## Why
消费修正、行为计划与撤销都依赖同一套写入校验。批量预览反向导入 service 的私有类，而消费汇总同时负责读库和算账，维护时容易遗漏一致性边界。

## What Changes
- 将事务、快照、撤销和写入校验集中到独立模块，让批量模拟与提交共用写入器。
- 将按币种汇总拆成可直接测试的计算函数，并通过现有入口调用。
- 不新增目标跟踪或自动提醒，不更改数据、权限、MCP 或数据库结构。

## Capabilities
### New Capabilities
无。
### Modified Capabilities
无。沿用 data-integrity、behavior-plans 和 spending 的现有行为。

## Impact
涉及 service.py、behavior_plans.py、两个独立模块及测试。无需新依赖或迁移。部署需同时携带新文件。
