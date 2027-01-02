# Design

## Context
根据已发布功能 b725bf2 和部署版本 355f858 整理。采集器位于独立的 Mac 项目 apple-screentime-mcp，云端服务不直接读取设备。

## Goals / Non-Goals
支持按设备对照前台时长与用户核对的官方分钟数。未闭合会话和切换空档不自动补算，不承诺与苹果报告完全一致。

## Decisions
- 按 UTC+8 自然日汇总全天和 23 点后的前台秒数。仅投递发生变化的摘要，收到匹配的回执后推进检查点。
- 复用 get_personal_context，要求 memory 授权、tag=screen-time 和 sensitive_confirmed=true。query 可指定日期。普通记忆查询不附带屏幕时间。
- 使用独立 SQLite 缓存，业务库仍为 v4。批次在同一事务中写入，按日期和设备保留修订版本。恢复历史值时校验当前版本并追加恢复记录，不进入业务撤销链。

## Risks / Trade-offs
Mac 离线、授权失效或设备同步滞后会造成缺测。回退时先暂停投递，旧服务忽略独立缓存。缓存不在主库快照中，恢复后只可在本地可用窗口内重推。详见[同步与恢复](../../../../docs/screen-time.md)。
