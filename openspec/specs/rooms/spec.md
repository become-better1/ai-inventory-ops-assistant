# 房间归类 Specification

## Purpose

房间变更应保护物品归属。

回归入口：`python -m unittest test_rooms`。

## Requirements

### Requirement: 删除房间
系统 SHALL 在确认的删除范围仍有效时，清除关联物品的房间引用，保留物品。

#### Scenario: 删除房间的处理结果
- **WHEN** 确认的删除范围仍有效
- **THEN** 清除关联物品的房间引用，保留物品

### Requirement: 预览过期
系统 SHALL 在确认前有物品新移入目标房间时，拒绝原删除计划，不部分执行。

#### Scenario: 预览过期的处理结果
- **WHEN** 确认前有物品新移入目标房间
- **THEN** 拒绝原删除计划，不部分执行
