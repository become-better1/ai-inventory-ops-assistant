# AI 个人生活助手

- 先读 README、openspec/config.yaml 和受影响的正式规格。对照测试区分已实现行为与规划。中文记录决策，保留 MCP 字段名。
- 只使用临时数据库和虚构数据。不得提交数据库、备份、隧道配置或凭证。开发验证无需访问线上服务。
- 写操作保留请求幂等、版本检查、事务内校验、快照及撤销。预览不能改变正式业务数据。工具契约变化要同步检查 mcp-tools.schema.json 和客户端兼容性。
- 变更用户可见行为时补充增量规格与回归场景。纯内部重构在变更元数据中声明 skip_specs: true。
- 在独立环境安装 requirements.txt 后执行 python -m unittest discover -q、python verify_local.py、python portfolio_demo.py 和 openspec validate --all --strict。按 README 的方式检查协议导出。
