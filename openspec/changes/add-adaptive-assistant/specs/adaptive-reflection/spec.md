# adaptive-reflection Delta
## Purpose
反馈复盘
## ADDED Requirements
### Requirement: 反馈复盘
系统 SHALL 根据反馈和重复情况调整提示等级并保留改进草案。

#### Scenario: 用户拒绝提醒
- **WHEN** 用户拒绝提醒
- **THEN** 抑制同主题主动建议且不自动修改规则
