# 消费汇总 Specification

## Purpose

按币种区分已知净额和可确认的最终净额。

回归入口：`python -m unittest test_service`。

## Requirements

### Requirement: 已知金额
系统 SHALL 在同币种购买、退款及转售收入金额齐全且无未知币种时，以最小货币单位计算购买减退款、取消和转售收入。

#### Scenario: 已知金额的处理结果
- **WHEN** 同币种购买、退款及转售收入金额齐全且无未知币种
- **THEN** 以最小货币单位计算购买减退款、取消和转售收入

### Requirement: 信息缺失
系统 SHALL 在有未知币种记录时，返回未知币种数量，标记整体及各组不完整且各组 net_minor 为空。

#### Scenario: 信息缺失的处理结果
- **WHEN** 有未知币种记录
- **THEN** 返回未知币种数量，标记整体及各组不完整且各组 net_minor 为空
