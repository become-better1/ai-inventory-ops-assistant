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

## 个人案例

选择助手后直接说“记为案例。到场后换装备花了时间，我觉得应该早到五分钟。回程又遇到堵车。”同一事件只存一份，可以拆成“活动准备”和“出行”等片段。每段可以有多个主题。无需评价成功或失败。

| 内容 | 来源与用途 |
| --- | --- |
| 原述 | 保存用户明确要求记录的事件，最多 2000 字，不静默截断 |
| 经历 | 按用户叙述拆分，不补造动机或因果 |
| 用户观点 | 例如“下次早到五分钟”。未表达时留空 |
| AI 观点 | 例如“换装备的其他活动可能也需要准备时间”。仅作参考，可要求省略 |

换一个新聊天，选择生活助手后直接问“明天去面试，路上怎么安排比较稳妥？”无需提示查询案例。如果回程堵车的经历与明天的路线有关，助手可以据此建议留出余量。换装备的细节与面试无关，就不应带入回答。具体效果见[跨场景实测](verification.md#个人案例验收与发布)。

可以说“把这条的出行主题改成交通拥堵”或“停用这个案例”。长期保存不自动过期，沿用现有备份和撤销机制。当前不做跨案例自动统计或规律更新。

- 保存使用 `save_memory`，以 `experience` 和 `source=user` 保存原述，自动添加 `personal-case` 标记。每条 1–16 个 `case_fragments`，每段 1–8 个 `topics`。用户确认原述不表示认可 `ai_view`。
- 用户说“查看我的案例”“查询个人案例”或想看有哪些主题时，调用 search_cases 省略 keywords，按 offset 分页，只列去重主题名，不猜关键词，不展示摘要、正文或片段。建议时优先使用只读 `search_cases`，明确授权后仅查非敏感有效案例，最多三条，不返回整篇原文。匹配依据为主题词和实际经历，AI 推测不能单独触发命中。检索依赖模型选择和关键词，未命中不代表从未有过类似经历。
- 完整管理或备用查询使用 `get_personal_context` 的授权 `memory` 域。`case_topic` 按主题或经历关键词匹配，多个词用空格分隔，命中任一词即可，返回 `partial_case=true` 的有效片段。近义词不会自动匹配。全量查询用 `tag=personal-case` 和 `status=confirmed`，可加 `query`，按需翻页。更正前读取完整记录，按 ID 和版本全量更新，不用片段覆盖原记录。
