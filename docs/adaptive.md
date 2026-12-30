# 个人生活助手 v4 使用说明

现行版本的统一入口、关联证据与主动提醒见[使用与运维](life-entry.md)。下文介绍仍可独立调用的基础工具。

## 三层指导

启动时 MCP 提供 core。对话中模型先按场景选择领域模块，再随依赖取理论与方法。L1 至 L3 表示内容复杂度。普通入库不需要成长理论。修改 core 后需重启并刷新连接。

例如用户说“连续一周按时放下手机，但还是很晚睡”，优先调用 `get_life_guidance`，使用 `intent="review"`，需要行为指导时同时传入 `requested_guidance=["behavior"]`。本轮返回的 `method` 已能支持普通复盘。若判断依赖已存目标或实践记录，按需通过 `get_growth_goal`、`get_growth_review` 核实。它们返回的 `recommended_guidance` 只是提示，已有方法足够时无需重读。将放手机的完成情况、睡眠变化、焦虑假设分开说明。用户不想继续时尊重选择。

- list_guidance 支持 domain 筛选。模块源是 instructions/*.md，头部使用 JSON 形式的 YAML，文件名与 name 一致，修改语义应提升整数 version。发布前检查 invalid 和模块清单。
- 仅在统一入口不可用、缺少模块或确需案例时用 `get_guidance` 补读。方法节选不能作为已读全文传入 `known`。详见[真实对话验收](verification.md#复盘指导去重)。
- get_guidance 的 detail 可取 summary、method 或 full。分页按 offset 和 limit 读取。仅当当前上下文仍有完整正文时，才把 name 到 revision 的映射传入 known。上下文压缩后重新获取。
- recommended_guidance 是建议。关键写入在提交前检查核心和相关依赖，将内容哈希随 operation_id 存进 guidance_usage。缺失或循环会回滚。审计只说明服务端当时解析了哪个版本，无法证明模型已阅读或执行。

## 个人上下文

get_personal_context 仅用于单用户可信客户端。purpose 写明用途，domains 指定本次范围，authorized_domains 传用户实际许可范围。可用环境变量 ASSISTANT_CONTEXT_DOMAINS 设置这一个工具的领域上限，逗号分隔，空串拒绝全部。原工具仍有独立权限。声明参数不构成身份认证。

例如只查学习资源，传入以下 request 内容。

```json
{"purpose":"查找现有学习资源","domains":["inventory","memory"],"authorized_domains":["inventory","memory"],"query":"耳机"}
```

业务表只投影少量字段，完整复盘使用原工具。updated_since 按 UTC 更新时间筛选，tag 和 status 仅筛记忆，topic 仅筛反思。默认同时返回 pending 和 confirmed，待验证项不能当作事实。sensitive_confirmed 控制敏感记忆，其他领域的授权仍应单独判断。

save_memory 只保存有授权的长期信息。纠错使用 memory_id、version 与完整新内容，确认后替换。拒绝设 rejected，过期设 expired，默认不参与建议。推断不能直接确认，用户核实后将来源改为 user 并记录证据。临时例外只留在会话。快照和备份保留历史，撤销不等于物理擦除。SQLite 文件须按私人资料保护。

## 动态反思

模型在对话内根据反馈选择 signal。记录前先按稳定的 topic 查询历史，避免同一问题换名后重复打扰。record_reflection 仅保存已授权的非敏感摘要。分别写入预期、观察、假设、建议和证据。相同信号连续出现时，普通建议从 P1 简短回应升至 P2 讨论调整，第三次起 P0 静默。decline 持续抑制该主题，只有明确 resume 才重新允许。P3 返回供审核的改进草案，不写文件或改规则。不同主题独立处理。

没有常驻监控或定时推送。静默等级用于指导模型，不能关闭其他客户端的通知。已有成长目标提示仍由原提示资格和拒绝记录控制。新写入复用 request_key 幂等和 undo 撤销。
