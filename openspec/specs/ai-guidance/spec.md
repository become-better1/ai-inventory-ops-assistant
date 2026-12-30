# ai-guidance Specification

## Purpose

按当前问题加载所需的指导模块及其依赖，避免重复返回相同内容。关键写入记录指导版本，指导不可用时回滚对应操作，其他独立查询仍可继续。

## Requirements

### Requirement: 按需指导
系统 SHALL 按依赖去重加载模块并记录关键操作所用版本。

#### Scenario: 关键指导不可用
- **WHEN** 关键指导不可用
- **THEN** 停止对应写入并保留无关查询

## Regression tests

`python -m unittest test_adaptive test_entry_audit`
