# ai-guidance Delta
## Purpose
按需指导
## ADDED Requirements
### Requirement: 按需指导
系统 SHALL 按依赖去重加载模块并记录关键操作所用版本。

#### Scenario: 关键指导不可用
- **WHEN** 关键指导不可用
- **THEN** 停止对应写入并保留无关查询
