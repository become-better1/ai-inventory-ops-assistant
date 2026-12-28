# 购买记录 Specification

## Purpose

按可靠订单身份避免重复记账。

回归入口：`python -m unittest test_orders test_purchase_corrections`。

## Requirements

### Requirement: 重复导入
系统 SHALL 在同一商户、订单号、明细行及商品内容使用新请求键再次导入时，不新增购买记录或库存。

#### Scenario: 重复导入的处理结果
- **WHEN** 同一商户、订单号、明细行及商品内容使用新请求键再次导入
- **THEN** 不新增购买记录或库存

### Requirement: 仅记历史
系统 SHALL 在用户仅导入历史消费时，保留购买记录但不增加当前库存。

#### Scenario: 仅记历史的处理结果
- **WHEN** 用户仅导入历史消费
- **THEN** 保留购买记录但不增加当前库存
