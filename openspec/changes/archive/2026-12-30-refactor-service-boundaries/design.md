# Design

## Context
Assistant._write 通过写锁与 BEGIN IMMEDIATE 串行化请求，校验后保存快照。计划预览在内存副本上运行，撤销前必须检查每条记录的版本及内容。

## Goals / Non-Goals
保持 Assistant 方法签名、请求摘要、错误码、SQLite 表和 MCP 输出。仅调整内部依赖，不改变匹配、时区和金额规则。

## Decisions
1. transactions.py 提供 Writer 与 TransactionOperations。沿用现有操作类组合方式，避免在批量预览中维护第二套校验。保留单事务内校验、倒序撤销及阶段位置临时让位。
2. spending.py 接收购买和事件行，按币种累计整数金额；未知币种影响所有组。保留原查询过滤条件和结果键。相比把规则写进 SQL，纯函数更容易覆盖未知值与转售收入。
3. 通过 Assistant 统一暴露现有接口，批量计划直接引用 Writer，消除延迟反向导入。

## Risks / Trade-offs
拆分可能遗漏模块引用、破坏幂等或改变未知金额标志。用原套件、独立汇总测试及实际 stdio 子进程验证。回退时一并恢复旧 service 和 behavior_plans 版本，无需数据迁移。
