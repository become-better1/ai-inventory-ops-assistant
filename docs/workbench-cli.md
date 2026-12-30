# 用 Workbench CLI 发布 AI 生活助手

已有服务器时，从这里开始。首次建机、隧道配置和数据库恢复见 [Linux 部署与维护](deployment.md)。本次在 Apple Silicon Mac 上使用阿里云 CLI 3.6.0 和 Workbench CLI 1.0.6。前者完成浏览器 OAuth 登录，后者复用该身份连接新加坡轻量应用服务器。

**验证范围**　已在本机完成认证、只读预检及隔离测试。v3 首次上线通过浏览器 Workbench 完成，随后才创建自动化 Skill。2026-12-29 已通过 CLI 完成正式版发布、备份校验和发布后检查。

## 已配置的机器如何使用

在 Codex 中按意图选择一句指令。

| 目标 | 示例 | 成功依据 |
| --- | --- | --- |
| 检查连接 | `$deploy-life-assistant 只检查服务器连接和服务状态` | 查看两项服务状态、结构版本、磁盘余量及 LIFE_READY |
| 验证提交 | `$deploy-life-assistant 只测试当前提交，不发布` | Local tests passed，附提交号和发布包摘要 |
| 正式发布 | `$deploy-life-assistant 提交并部署生活助手，完成后核对健康状态` | LIFE_DEPLOYED 后的完整提交号与目标一致，再次预检并验收客户端 |

本机 Skill 位于 `~/.codex/skills/deploy-life-assistant/`，不随本仓库分发。换机时需另行迁移经审核的 Skill，核对脚本中的项目目录、虚拟环境、地域和服务账号，重新登录。不要复制旧机器的令牌。

## 1. 安装两个 CLI

在 Mac 终端执行。Workbench 安装到用户目录，安装器会校验下载包的 SHA256。若新终端找不到命令，请把下方 PATH 设置加入自己的 shell 配置。

```bash
brew install aliyun-cli
mkdir -p "$HOME/.local/bin"
export PATH="$HOME/.local/bin:$PATH"
installer=$(mktemp)
curl -fsSL https://workbench-cli.oss-cn-hangzhou.aliyuncs.com/install.sh -o "$installer" &&
  bash "$installer" -d "$HOME/.local/bin"
aliyun version
workbench version
```

## 2. 配置可续期的 OAuth 身份

```bash
aliyun configure --mode OAuth --profile life
```

1. 本次账号选择中国站 `0`，服务器所在地域另填 `ap-southeast-1`。站点与服务器地域是两个选项。
2. 浏览器打开阿里云官方应用 `official-cli`。首次可能需要账号管理员批准应用，再由当前用户同意 OpenID 和获取 STS 凭证的权限。管理员授权影响账号内应用访问范围，先核对页面说明。若启用按需分配，仅分配需要使用的身份。
3. 浏览器显示授权成功后，回到终端填默认地域，保留 JSON 输出并选择中文。不要把回调地址、令牌、密钥或完整配置粘贴到聊天、工单或仓库。
4. 执行以下命令。提示 Aliyun Profile 时显式填 `life`，语言选 `zh`。第二条命令把 Workbench 当前配置切到 `life`，也会影响未显式指定配置的后续调用。

```bash
workbench config --mode AliyunCLI --profile life
workbench config switch --profile life
stat -f '%Lp %N' ~/.aliyun/config.json ~/.workbench/config.json
```

本机两个配置文件权限均为 `600`。OAuth 使用当前身份，Profile 名称不会限制云端权限。尽量使用专用 RAM 身份，核对 `swas-open:ListInstances`、`swas-open:LoginInstance` 和 `swas-open:EndInstanceSession` 的授权范围。OAuth 失效时重新执行登录命令。撤销整个官方应用会影响其他使用者。

## 3. 只读预检

首次在本机将核对过的实例 ID 单独保存到 `~/.config/deploy-life-assistant/instance-id`，文件只写一行 32 位十六进制 ID，不提交到 Git。已有配置无需改写。

```bash
skill="$HOME/.codex/skills/deploy-life-assistant"
bash "$skill/scripts/deploy.sh" check
```

脚本以 admin 身份检查工作目录、数据库文件、非交互 sudo、主服务和备份定时器、数据库结构与完整性、磁盘空间。应同时看到两行 `active` 和 `LIFE_READY`，还要人工检查磁盘余量。该模式不检查 HTTP 端点，也不写入业务数据。

没有安装本机 Skill 时，可单独验证 Workbench 连接。先在当前终端设置已核对的 INSTANCE_ID。

```bash
workbench exec --profile life --product swas -r ap-southeast-1 \
  -i "${INSTANCE_ID:?请设置目标实例}" --user-name admin \
  -c 'id -un && systemctl is-active personal-assistant personal-assistant-backup.timer'
```

## 4. 从提交到上线

在项目根目录运行。需要 Git、已登录的 GitHub CLI、OpenSpec 和装好依赖的独立 Python 环境。先检查提交范围及全部待打包代码，排除私人资料和凭据。脚本只打包已提交的 HEAD，工作区不干净时会退出。

```bash
skill="$HOME/.codex/skills/deploy-life-assistant"
bash "$skill/scripts/deploy.sh" test
```

`test` 只在本机检查代码，不会部署测试版。2026-12-29 的[四阶段发布](verification.md)还在正式发布前执行了以下独立步骤。

1. 从已通过 CI 的提交打包，校验上传摘要，在隔离目录运行测试。用独立账号、隧道及虚构数据库启动测试服务，确认测试账号无法读取正式库。
2. 只刷新测试插件。用自然语言验收个人查询、倾诉和翻译，核对后台调用及测试库写入次数。涉及记账的验收仅在测试版进行。
3. 记录结果和限制，确认可发布后再对同一提交执行正式发布。当时在正式插件刷新后另开未预选应用的只读对话，观察是否自动调用。

个人案例版 `e9044f8` 在测试插件刷新成功后完成三次独立对话验收，再以同一提交执行正式发布。正式插件刷新后核对 50 个工具的契约摘要和一次只读查询。若客户端提示无法更新应用，先检查测试服务及连接，重试刷新并确认“工具已刷新”后新开聊天。无需重新写入案例或更改权限。见[验收与发布记录](verification.md#个人案例验收与发布)。

当前按[日常验收标准](life-entry.md#日常验收)先选应用，不指定具体工具。2026-12-30 的[复盘指导去重发布](verification.md#复盘指导去重)先刷新测试版工具，逐次核对三次真实回复和审计记录。通过后对同一提交执行 `release`，核对发布标识、健康状态和工具契约，再刷新正式插件并用原题只读复测。

本地测试使用临时目录，运行单元测试、结构检查和演示，重新导出并比较 MCP 工具契约，再验证 OpenSpec。仅在明确要求上线、已推送目标提交且 CI 通过后执行下一条。脚本本身不会提交或推送代码。

```bash
bash "$skill/scripts/deploy.sh" release "$(git rev-parse HEAD)"
```

1. 本地重新测试，核对完整提交号、远端 main 和对应 push 触发的 tests.yml 结果。
2. 通过只读预检后上传发布包。服务器验证摘要、取得发布锁、比较依赖并进行隔离测试。依赖变化时先评估虚拟环境。脚本采用文件复制，涉及旧文件删除或重命名时须另行核对。
3. 保存旧程序，停止主服务，生成并验证 SQLite 一致性备份，执行显式迁移，安装代码并核对结构与工具数。
4. 重启后检查回环地址的 `/healthz` 和 `/readyz`、主服务及备份定时器。出现 `LIFE_DEPLOYED <完整提交号>` 后再跑一次 check。若工具契约变化，在 ChatGPT 原插件设置中点击「刷新工具」，保持权限不变，确认刷新结果。

## 5. 出错后如何处理

| 现象 | 处理 |
| --- | --- |
| 后台进程启动超时，日志提示找不到 default | 确认目标身份后执行 `workbench config switch --profile life`，再运行 check。本次已复现并修复 |
| 浏览器能登录但 exec 或 upload 不可用 | 核实 OAuth 身份、地域、RAM 权限和会话协议。轻量服务器回退到 SSM 时仅支持交互连接 |
| CLI 超时或没有成功标识 | 不立即重复发布。检查远端服务状态和本次 `~/life-<提交号>-*.tgz.d/` 下的 test.log、verify.log、demo.log |
| 停服后失败 | 备份阶段失败会尝试启动原服务。后续阶段没有自动回滚。核实 old/、backup.path 和数据库版本，先保护新增写入，再按[离线恢复步骤](deployment.md)验证副本并配套恢复 |

官方参考包括[阿里云 CLI 安装](https://help.aliyun.com/zh/cli/install-update-alibaba-cloud-cli)、[OAuth 登录](https://help.aliyun.com/zh/cli/oauth-credentials)、[Workbench 凭证复用](https://help.aliyun.com/zh/ecs/user-guide/install-and-configure-workbench-cli-credentials)和[轻量服务器连接限制](https://help.aliyun.com/zh/simple-application-server/user-guide/connect-to-a-lightweight-application-server-through-workbench-cli)。
