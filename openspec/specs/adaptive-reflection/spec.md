# adaptive-reflection Specification

## Purpose

根据用户对建议的反馈和同一问题出现的次数调整提醒频率。用户拒绝后停止同主题的主动建议，保留可供用户审核的改进草案，不自动修改已有规则。

## Requirements

### Requirement: 反馈复盘
系统 SHALL 根据反馈和重复情况调整提示等级并保留改进草案。

#### Scenario: 用户拒绝提醒
- **WHEN** 用户拒绝提醒
- **THEN** 抑制同主题主动建议且不自动修改规则

## Regression tests

`python -m unittest test_adaptive test_life_intervention`
