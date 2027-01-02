# 屏幕时间观察

Mac 上的 apple-screentime-mcp 使用 daily_sync.py 独立投递。仅同步 UTC+8 自然日、mac 或 iphone、前台秒数、23 点至午夜的前台秒数、可选的用户核对分钟及标记。没有设备 ID、应用名称、网址、逐条事件。原始活动留在 Mac。Mac 端只向已配置的 life 实例投递，云端通过受限目录、摘要校验和字段白名单接收。

## 读取

沿用 get_personal_context。用户允许读取屏幕时间才传 domains 和 authorized_domains 为 ["memory"]，sensitive_confirmed 为 true，tag 为 screen-time。query 可指定 YYYY-MM-DD，不填则按日期倒序分页。普通记忆和案例查询不附带这些观察。缺少授权时拒绝，不使用其他工具绕行。

有 apple_minutes 时优先报告该日官方总量。前台记录仅为估算。partial_day、in_progress 表示日未结束或会话未结束，missing、coverage、synced_late 表示未知、覆盖不足或同步可能滞后。switch_gap、unpaired、overlap、long_session、mismatch 表示切换空档、配对异常、重叠、超长或与官方差异较大。检查 received_utc 与日期，缺失时不报零。不能根据总时长推断具体应用、动机、入睡时间或是否完成目标。

## 运维

独立缓存位于主库文件名追加 .screen.sqlite3 的路径，不修改业务库。相同日期设备的相同内容重放不新增版本。异常整批回滚。管理员可用 screen_time.restore(db, day, device, version, expected) 指定旧版本与当前版本，追加恢复版本。恢复前先暂停定时同步并纠正上游。独立缓存未纳入主库备份，恢复缓存后可用 Mac 端 --force --send 重推覆盖窗口。回退服务时先暂停同步，旧代码不会读取缓存。
