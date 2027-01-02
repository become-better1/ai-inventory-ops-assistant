# 每日健康摘要

用户明确允许查看健康摘要后，可询问“帮我对照最近两天的睡眠时长和活动量”。仅按 UTC+8 同步日期、睡眠分钟、步数和步行跑步距离（米）。不上传原始 JSON、数据源名称、心率、呼吸、睡眠阶段、训练或定位。缺失不表示零，当日可能仍有更新。不能据此诊断、推断动机或自动调整成长目标。

## 同步安排

当前 Mac 的 Codex 本机任务每天本地时间 10:30、22:30 运行，和屏幕时间任务错开 15 分钟。手机导出到 iCloud 与 Mac 投递到云端是两步，文件更新不代表云端已更新。收到的版本时间只表示最后一次内容变化，不能代替任务运行记录。查看[验收记录](verification.md#每日健康摘要验收与发布)。

## Mac 采集

将 [sync_health.py](../clients/mac/sync_health.py) 与独立 apple-health-mcp 项目的 health_reader.py 放在同一目录。依赖该读取器的本地导出目录发现功能、OpenSSL 3 或更新版本和已绑定目标实例的 Workbench life 配置。云端更新不会自动替换 Mac 脚本。

- 当前支持 Health Auto Export 日汇总和带 sleepStart、sleepEnd 的已汇总睡眠。按醒来日归属睡眠，活动按自然日。相同日期相同指标的重复值只保留一次，冲突或不支持的单位停止投递，不累计多个来源。没有核实具体健康数值与 Apple 健康界面一致。
- 在 Mac 采集目录运行 `/usr/bin/python3 -B sync_health.py` 预览条数。加 `--send` 才上传。首次只取昨天和今天，此后回看最近七天和当天，离线补传最多 31 天，不早于首次范围。仅回执成功后更新本机检查点，窗口内可加 `--force` 重播。
- 自动同步依赖 Mac 在线、Codex 运行、iCloud 下载完成、Workbench 认证有效。若源文件过期或不可读，先检查导出和本地权限。暂停同步请停用 Codex 中相应任务，停用不会删除既有数据。
- 在仓库的 clients/mac 目录用 `python3 -m unittest -q test_sync_health` 运行虚构样本测试。

## 接收和授权

服务器在运行账户私有目录 .life-health 中生成专用 CMS 证书与 key.pem。仅通过已认证渠道把公开证书安装到 Mac 的 `~/Library/Application Support/LifeHealthSync/recipient.pem`。Mac 用 AES-256-GCM 加密后才通过 Workbench 传输，服务端检查包摘要、解密并校验允许字段。密钥、暂存文件、检查点不得提交。服务端存储的是解密后的最小摘要，依赖受限文件权限保护。

接收器 [health_daily.py](../health_daily.py) 在独立 .health.sqlite3 文件中按日保存版本。相同内容不新增版本，非法批次或丢失旧字段时整批回滚。管理员可暂停同步并用 health_daily.restore(db, day, version, expected) 指定历史和当前版本追加恢复记录。该缓存不在业务库快照中。回退时先暂停同步，旧服务不提供本查询。

沿用 get_personal_context，domains 和 authorized_domains 均为 ["memory"]，tag 为 health-daily，用户单独允许健康读取后才传 sensitive_confirmed=true。query 可传 YYYY-MM-DD，省略则按日期倒序分页。屏幕时间和健康数据须分别授权。查询入口沿用可信宿主声明，不提供独立用户身份认证。比较睡眠和前一晚屏幕使用时需说明时间窗口不同，不能认定因果关系。
