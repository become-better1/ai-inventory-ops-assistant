# 消费准则 Specification

## Purpose

保存用户准则，尊重用户自行决定的购买。

回归入口：`python -m unittest test_rules`。

## Requirements

### Requirement: 购买例外
系统 SHALL 在用户记录与准则不一致的消费时，允许记录且不擅自修改准则。

#### Scenario: 购买例外的处理结果
- **WHEN** 用户记录与准则不一致的消费
- **THEN** 允许记录且不擅自修改准则

### Requirement: 重复内容
系统 SHALL 在新准则忽略空白和大小写后与未删除准则一致时，拒绝重复创建。

#### Scenario: 重复内容的处理结果
- **WHEN** 新准则忽略空白和大小写后与未删除准则一致
- **THEN** 拒绝重复创建
