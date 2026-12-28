# 备份恢复与迁移 Specification

## Purpose

保护数据库离线维护的可恢复性。

回归入口：`python -m unittest test_maintenance test_migrations`。

## Requirements

### Requirement: 备份
系统 SHALL 在数据库存在已经提交的 WAL 数据时，备份包含已提交记录。

#### Scenario: 备份的处理结果
- **WHEN** 数据库存在已经提交的 WAL 数据
- **THEN** 备份包含已提交记录

### Requirement: 恢复受阻
系统 SHALL 在服务仍持有占用锁或备份损坏时，拒绝恢复且不覆盖目标数据库。

#### Scenario: 恢复受阻的处理结果
- **WHEN** 服务仍持有占用锁或备份损坏
- **THEN** 拒绝恢复且不覆盖目标数据库
