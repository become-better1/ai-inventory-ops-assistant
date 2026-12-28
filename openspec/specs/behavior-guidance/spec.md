# 阶段提醒 Specification

## Purpose

按实际阶段和适用条件提供提醒。

回归入口：`python -m unittest test_behavior_matching test_behaviors`。

## Requirements

### Requirement: 缺少阶段
系统 SHALL 在时间已晚但无法确定当前阶段时，先请求用户确认，不声称已完成前序阶段。

#### Scenario: 缺少阶段的处理结果
- **WHEN** 时间已晚但无法确定当前阶段
- **THEN** 先请求用户确认，不声称已完成前序阶段

### Requirement: 停用安排
系统 SHALL 在规则或所属流程被停用时，不推荐该安排。

#### Scenario: 停用安排的处理结果
- **WHEN** 规则或所属流程被停用
- **THEN** 不推荐该安排
