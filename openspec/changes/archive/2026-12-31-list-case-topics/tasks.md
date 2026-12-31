# Tasks

## 1. 实现与验证
- [x] 1.1 更新 search_cases、工具描述、Instructions、审计和 MCP 契约。
- [x] 1.2 用临时库运行 `python -m unittest test_mcp.MCPChecks.test_case_topics_only test_mcp.MCPChecks.test_case_fragment_roundtrip`，检查拒绝授权、敏感和过期过滤、去重分页、空页和关键词检索。

## 2. 发布
- [x] 2.1 在测试版只问“查看我的案例”，确认列出六个主题，未显示内容。
- [x] 2.2 发布正式版并记录服务器只读检查结果和客户端限制。

详见[验收记录](../../../../docs/verification.md#案例主题列表验收与发布)。正式版 ChatGPT 工具刷新和手机端复测未完成，按用户决定跳过。
