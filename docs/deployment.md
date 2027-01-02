# Linux 部署与维护

本项目已在 Ubuntu 24.04、2 核 2 GiB 的单用户云服务器运行。下面使用通用配置，不含作者的服务器地址、组织或隧道标识。

已有实例的日常更新请先读 [Workbench CLI 与自动化发布](workbench-cli.md)。本机 CLI 的 OAuth 身份仅用于运维，服务器运行 MCP 隧道仍使用原有服务凭据。

[屏幕时间版本](verification.md#屏幕时间验收与发布)沿用业务库 v4 和现有 MCP 工具。Mac 定时投递与云端服务分别运行。**主库快照不包含屏幕时间缓存**，恢复时须单独核对其版本及可回补的日期范围。参见[缓存恢复](screen-time.md#运维)和[同步排障](screen-time.md#运行与排障)。

[2026-12-29 发布记录](verification.md)涵盖测试版隔离、正式库备份、插件刷新与只读对话复核。本次发布沿用 SQLite v4。仅当现有数据库版本较旧时才需要下方升级流程。

## 本地与云端分别做什么

本地演示直接调用 Python 业务服务。远程实际使用由官方安全隧道承接 ChatGPT 请求，再启动 stdio MCP 子进程。MCP 程序自身不监听公网端口。

## 准备环境

```bash
sudo apt-get update
sudo apt-get install -y python3-venv unzip ca-certificates
mkdir -p /home/admin/personal-assistant
chmod 700 /home/admin/personal-assistant
# 将本项目代码放到上述目录后执行
cd /home/admin/personal-assistant
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python portfolio_demo.py
```

执行 README 中的完整测试命令。使用其他账号或目录时，需要同步修改 deploy 下所有服务文件中的路径及 User/Group。

## 安全隧道与凭据

通过官方 tunnel-client 发布渠道获取适合系统的版本，核对官方 SHA256 后解压到 `tools/tunnel-client/`。本次实际使用 v0.0.20；未来安装应以所选版本对应的官方文件为准。

复制 `deploy/tunnel.example.yaml` 为 `deploy/tunnel.yaml`，填写自己已有的隧道 ID。依照 OpenAI 安全隧道的访问控制流程完成组织、工作区和 ChatGPT 应用关联。

运行 API 凭据需要对应的 Tunnels Read + Use 权限。通过隐藏输入与受控的凭据管理方式，将 `CONTROL_PLANE_API_KEY` 配置给服务。示例 systemd 期望读取 `/etc/personal-assistant/tunnel.env`，该目录应为 root 所有、700 权限，文件为 root 所有、600 权限。不要把凭据提交到仓库或直接放入命令参数。

## 初始化与服务管理

新安装创建空数据库：

```bash
.venv/bin/python database.py --db data/personal.sqlite3
```

已有数据应先停止旧服务，使用 maintenance.py 一致性备份后迁移，避免双端同时写入。不要把演示库冒充真实业务数据。

检查客户端可执行权限、路径、数据库与凭据均准备好后：

```bash
sudo install -m 644 deploy/personal-assistant.service deploy/personal-assistant-backup.service deploy/personal-assistant-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now personal-assistant.service personal-assistant-backup.timer
sudo systemctl status personal-assistant --no-pager
sudo journalctl -u personal-assistant -n 30 --no-pager
```

服务异常退出后等待 10 秒重启。NoNewPrivileges、PrivateTmp 和只读系统目录减少进程影响范围，项目目录允许写入。它们不构成完整安全隔离或独立服务账号。

`deploy/health.url` 保存仅监听回环地址的健康检查地址，可据此访问 `/healthz` 与 `/readyz`。应用查询成功仍应通过 MCP 客户端进一步验证，不能只以进程存在判断业务正常。

## 备份与恢复

```bash
sudo systemctl start personal-assistant-backup
systemctl show personal-assistant-backup -p Result
systemctl list-timers personal-assistant-backup.timer
```

定时器按服务器时区每日 03:00 触发，随机延迟不超过 15 分钟，停机错过后补跑。备份在项目 `backups/`，数据库和 `.manifest.json` 必须成对保留。该配置没有自动异地传输或清理策略。

恢复时先停止主服务，使用下面模板；将 BACKUP.sqlite3 替换为已验证的备份路径：

```bash
sudo systemctl stop personal-assistant
.venv/bin/python maintenance.py verify backups/BACKUP.sqlite3
.venv/bin/python maintenance.py restore backups/BACKUP.sqlite3 --db data/personal.sqlite3 --confirm-replace
# 仅在验证和恢复成功后启动
sudo systemctl start personal-assistant
```

模式校验拒绝不匹配的数据库，不会自动执行未来版本的结构迁移。升级前应先准备兼容的迁移与回滚方案。

## 结构 v1、v2 或 v3 升级到 v4

新建数据库直接使用结构 v4。已有结构 v1、v2 或 v3 数据库必须先停止业务服务，保留可恢复备份，再执行：

```sh
python database.py migrate --db /path/to/assistant.sqlite3
```

迁移工具先备份，校验既有结构并在事务中应用增量；业务进程拒绝使用未升级的旧数据库。原始 `schema.sql` 保持不可变，增量位于 `migrations/`。先在备份副本演练并核验迁移结果，再恢复服务。回退旧代码时必须配套恢复旧结构备份，恢复点后的写入需要另行处理。

v4 增加个人记忆、反思和指导版本审计。发布前须打包 instructions/ 全目录，备份旧目录并整目录替换，避免残留废弃模块。用 list_guidance 确认 invalid 为空且核心和领域模块齐全。v3 新增成长目标及相关记录，旧提醒不会自动创建目标。升级后应核对版本、旧库存和操作历史，重启新版服务并刷新客户端工具列表，确认默认发现 49 个工具，LIFE_ENTRY=0 时发现 47 个。授权摘要、成长反馈及快照需要与其他私人数据同等保护。

离线回退时停止服务，另行备份 v4 新写入。使用新版维护工具核验迁移前备份和对应清单，先恢复到独立路径，再由匹配旧结构的服务读取。下面的路径仅为占位示例。

```sh
python maintenance.py verify /path/to/before-migrate.sqlite3
python maintenance.py restore /path/to/before-migrate.sqlite3 --db /path/to/isolated-rollback.sqlite3 --confirm-replace
```

核对记录后再切换服务路径。不要用旧程序直接打开 v4 数据库。可通过 `python -m unittest test_migrations.MigrationChecks.test_v2_upgrade_rollback_and_restore` 在临时库演练。
