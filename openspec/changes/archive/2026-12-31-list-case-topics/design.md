# Design

## Context
根据已发布提交 8e4c21a 整理。原有 search_cases 必须提供关键词。

## Goals / Non-Goals
让用户先看主题，再按需查询片段。浏览不返回案例标识、观点、摘要或原文。

## Decisions
search_cases 省略 keywords 时仍检查用户授权和 memory 访问范围。SQLite 从有效、已确认、非敏感案例中提取主题，去重排序后按 offset 和 limit 分页，默认每页 10 个，仅返回 topics 和 has_more。提供关键词时每页最多返回三条匹配案例的相关片段。

沿用 SQLite v4，只读查询不产生业务写入或撤销快照。审计记录命中的领域。

## Risks / Trade-offs
旧客户端可能仍要求关键词，需刷新工具。分页期间若主题有变化，可从首页重新查询。回退时恢复上一版服务和工具定义，无需回退数据库。
