# 物品与数量 Specification

## Purpose

区分已有物品与新消费，保留数量变动依据。

回归入口：`python -m unittest test_owned test_quantities`。

## Requirements

### Requirement: 登记已有物品
系统 SHALL 在用户登记已有物品时，库存增加且不产生购买支出。

#### Scenario: 登记已有物品的处理结果
- **WHEN** 用户登记已有物品
- **THEN** 库存增加且不产生购买支出

### Requirement: 数量分配不明确
系统 SHALL 在同类物品分属多组且减少总量时未指定分配时，拒绝猜测扣减来源，保留原数量。

#### Scenario: 数量分配不明确的处理结果
- **WHEN** 同类物品分属多组且减少总量时未指定分配
- **THEN** 拒绝猜测扣减来源，保留原数量
