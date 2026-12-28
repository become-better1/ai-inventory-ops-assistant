# 退货与退款更正 Specification

## Purpose

将退货与原购买关联并保护金额一致性。

回归入口：`python -m unittest test_service test_return_corrections`。

## Requirements

### Requirement: 部分退货
系统 SHALL 在从多件库存中退回部分数量时，保留剩余在用数量并记录退货事件。

#### Scenario: 部分退货的处理结果
- **WHEN** 从多件库存中退回部分数量
- **THEN** 保留剩余在用数量并记录退货事件

### Requirement: 扣减超额
系统 SHALL 在已知购买金额且累计退款将超过该金额时，拒绝变更，库存与金额保持原状。

#### Scenario: 扣减超额的处理结果
- **WHEN** 已知购买金额且累计退款将超过该金额
- **THEN** 拒绝变更，库存与金额保持原状
