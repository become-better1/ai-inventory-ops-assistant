# 屏幕时间观察

Mac 上的 apple-screentime-mcp 使用 daily_sync.py 独立投递。仅同步 UTC+8 自然日、mac 或 iphone、前台秒数、23 点至午夜的前台秒数、可选的用户核对分钟及标记。没有设备 ID、应用名称、网址、逐条事件。原始活动留在 Mac。Mac 端只向已配置的 life 实例投递，云端通过受限目录、摘要校验和字段白名单接收。

## 读取

沿用 get_personal_context。用户允许读取屏幕时间才传 domains 和 authorized_domains 为 ["memory"]，sensitive_confirmed 为 true，tag 为 screen-time。query 可指定 YYYY-MM-DD，不填则按日期倒序分页。普通记忆和案例查询不附带这些观察。缺少授权时拒绝，不使用其他工具绕行。

有 apple_minutes 时优先报告该日官方总量。前台记录仅为估算。partial_day、in_progress 表示日未结束或会话未结束，missing、coverage、synced_late 表示未知、覆盖不足或同步可能滞后。switch_gap、unpaired、overlap、long_session、mismatch 表示切换空档、配对异常、重叠、超长或与官方差异较大。检查 received_utc 与日期，缺失时不报零。不能根据总时长推断具体应用、动机、入睡时间或是否完成目标。

## 运维

独立缓存位于主库文件名追加 .screen.sqlite3 的路径，不修改业务库。相同日期设备的相同内容重放不新增版本。异常整批回滚。管理员可用 screen_time.restore(db, day, device, version, expected) 指定旧版本与当前版本，追加恢复版本。恢复前先暂停定时同步并纠正上游。独立缓存未纳入主库备份，恢复缓存后可用 Mac 端 --force --send 重推覆盖窗口。回退服务时先暂停同步，旧代码不会读取缓存。

## 自动同步

采集端在 Mac 的独立项目 `apple-screentime-mcp` 中。只部署本仓库不会启动采集。当前 Mac 上的 Codex 本地任务已启用，计划每天本地时间 **10:15 和 22:15** 执行。统计日固定按 UTC+8 划分。Mac 需要开机，Codex 需要能运行任务并读取 Biome，网络和 Workbench 的 `life` 登录也需可用。

1. `screentime_reader.py` 从本机及同步到 Mac 的 iPhone 读取前台事件。采集器将已配对区间按日截断并合并重叠，分别统计全天和 23 点后时长。应用切换空档、未闭合事件和超过四小时的单段不自动补算。
2. `daily_sync.py` 首次处理昨天和今天。此后通常回查前七天和当天，不早于首次覆盖日。离线恢复时最多处理最近 31 个自然日，实际范围取决于本机保留的事件。仅投递摘要发生变化的日期和设备。
3. Workbench 将批次上传至受限临时目录。服务器用 [screen_time.py](../screen_time.py) 校验文件摘要、字段和取值后，在事务内按日期和设备写入。客户端收到匹配的回执后才推进检查点。重复发送相同内容不增加版本。
4. 本机状态位于 `~/Library/Application Support/LifeScreenSync/`。`checkpoint.json` 保存进度和内容摘要，`apple.json` 保存按日期、设备人工核对的分钟数。两者都不提交到仓库。

**为什么晚间查询可能缺少 23 点后的数据？** 22:15 的任务早于统计时段。应等次日同步后再复盘，并核对手机同步进度。即使任务成功，设备端仍可能延迟。

## 运行与排障

以下命令均在 Mac 的 `apple-screentime-mcp` 目录运行。第一条只做预览，第二条会发送变更到已配置的生活助手。

```bash
/usr/bin/python3 -B daily_sync.py
/usr/bin/python3 -B daily_sync.py --send
```

| 现象 | 检查与处理 |
|---|---|
| 看不到昨日记录 | 查看 Codex 本机计划任务最近运行结果，再检查 iPhone 是否同步到 Mac。确认日期、设备和授权范围。 |
| 拒绝读取、设备不唯一或没有事件 | 检查实际执行任务的宿主权限、设备识别与数据覆盖。不要用零时长覆盖旧记录。 |
| 上传或回执失败 | 检查网络、Workbench 会话和登录状态。恢复后重跑增量命令，核对回执。 |
| 重跑显示零变更 | 先核对云端对应日期和设备。相同摘要不会生成新版本，`received_utc` 是版本写入时间，不能单独证明定时任务最近成功。 |

测试结果和待验证项见[屏幕时间验收与发布](verification.md#屏幕时间验收与发布)。
