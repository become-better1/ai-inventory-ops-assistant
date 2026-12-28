# 写入与撤销 Specification

## Purpose

确保写入可重试，撤销不覆盖后续修改。

回归入口：`python -m unittest test_service test_behavior_plans`。

## Requirements

### Requirement: 重复请求
系统 SHALL 在请求键和操作内容完全相同时，返回原结果及操作编号，不重复写入。

#### Scenario: 重复请求的处理结果
- **WHEN** 请求键和操作内容完全相同
- **THEN** 返回原结果及操作编号，不重复写入

### Requirement: 键冲突
系统 SHALL 在已有请求键被用于不同内容时，返回 KEY_CONFLICT 且不产生新记录。

#### Scenario: 键冲突的处理结果
- **WHEN** 已有请求键被用于不同内容
- **THEN** 返回 KEY_CONFLICT 且不产生新记录

### Requirement: 撤销冲突
系统 SHALL 在目标记录在原操作后发生修改时，拒绝整个撤销并保留后续修改。

#### Scenario: 撤销冲突的处理结果
- **WHEN** 目标记录在原操作后发生修改
- **THEN** 拒绝整个撤销并保留后续修改
