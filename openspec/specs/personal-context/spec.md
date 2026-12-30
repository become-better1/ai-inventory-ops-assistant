# personal-context Specification

## Purpose

在用户授权和服务端许可的范围内查询个人记录，区分已确认的信息与待验证的推测。修正时检查记录版本，保留可撤销的历史，并单独保护敏感信息。

## Requirements

### Requirement: 授权查询
系统 SHALL 区分假设与确认信息并保留可撤销的修正记录。

#### Scenario: 查询未授权领域
- **WHEN** 查询未授权领域
- **THEN** 拒绝读取

## Regression tests

`python -m unittest test_adaptive test_migrations test_life_integration`
