# Tasks

## 1. 采集与同步
- [x] 1.1 对照分设备官方报告，保留估算差异和未知空档。在 Mac 采集项目运行 `/usr/bin/python3 -B -m unittest -q test_daily_sync`，覆盖跨日、重叠、缺失、读取失败和重试。
- [x] 1.2 配置本机计划任务，手动验证首次投递、重复投递和无变化增量检查。

## 2. 授权与发布
- [x] 2.1 运行 `python -m unittest -q test_mcp.MCPChecks.test_screen_summary_scope test_mcp.MCPChecks.test_screen_invalid_batch`，验证拒绝越权、非法批次回滚、幂等和版本恢复。
- [x] 2.2 接入成长、记忆、行为和复盘指导，验证正式版 MCP 读回与拒绝路径，记录部署和回退方法。

## 后续观察
归档时未确认 iPhone 少计的根因，未完成视频对照实验、首次无人值守触发和手机端自然对话验收。详见[验收记录](../../../../docs/verification.md#屏幕时间验收与发布)。
