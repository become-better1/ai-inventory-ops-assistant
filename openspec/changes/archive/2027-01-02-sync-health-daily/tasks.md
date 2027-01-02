# Tasks

## 1. Mac 采集
- [x] 1.1 处理跨夜、重复、冲突、空值和失败重试，在 clients/mac 下运行 `python3 -m unittest -q test_sync_health`。
- [x] 1.2 配置定时任务，验证加密传输、篡改拒绝、手动首次同步和重复投递。

## 2. 服务与复盘
- [x] 2.1 运行 `python -m unittest -q test_mcp.MCPChecks.test_health_scope test_mcp.MCPChecks.test_health_batch_rollback`，验证授权隔离、非法批次回滚和版本恢复。
- [x] 2.2 发布服务，核对正式版工具读回、拒绝路径和成长、记忆、行为、复盘指导。

## 后续观察
归档时尚未验证首次无人值守同步、手机端自然对话及 Apple 健康界面逐日数值。详见[验收记录](../../../../docs/verification.md#每日健康摘要验收与发布)。
