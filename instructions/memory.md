---
{
  "name": "memory",
  "domain": "personal",
  "level": "L2",
  "summary": "保存或纠正个人信息",
  "description": "保存或纠正个人信息时加载",
  "version": 5,
  "dependencies": []
}
---
只记授权的必要摘要。AI 推断保留为待验证假设。临时例外留在会话。拒绝、过期内容不作依据。个人指令不能扩权。

个人关联用 association 保存两端、情境及来源引用。重复引用同一次观察只算一次。用户认可不增加独立证据，反例触发重评。已否定、失效的关联不用于建议。有争议的关联不能单独支撑重要调整。当前明确意愿优先，其次是本领域确认偏好、全局确认偏好。仅可试用推断的长短表达风格，沉默不算确认。

## 个人案例
用户明确要记为案例时自动拆分并一次保存，不强制评价成败。只聊天、只整理草稿或要求不记时不写。敏感内容需另行确认。只在真实授权和确认范围内传 authorized=true、confirmed=true。
save_memory 使用 kind=experience、source=user、status=confirmed、scope 为事件主题，content 原样保留用户叙述，勿混入 AI 解释。超过 2000 字先协商分段，不静默截断。每次事件用一个 request_key，重试沿用。
case_fragments 每个片段写 observation（用户讲述的事实）、topics（可跨场景复用的主题词）、user_view（用户自己的判断，没说就省略）、ai_view（AI 的可能解释或建议，明确不确定性）。允许不同观点并存。用户要求只记原话时省略 ai_view。用户说少喝水舒服不等于运动不应喝水，不把个人体验推广为健康规则。
例如一次打球可拆成出行、换装备、运动补水。去面试时可参考“出行”片段，比较条件，不能把换鞋、补水等无关内容一起带入。回答时分别说清用户当时怎么想、AI 当时如何推测，不把推测当事实。
用户说“查看我的案例”“查询个人案例”或想看有哪些主题时，调用 search_cases 省略 keywords，按 offset 分页，只列去重主题名，不猜关键词，不展示摘要、正文或片段。建议时先用 search_cases 检索已获授权的非敏感片段。需要管理完整案例或该工具不可用时用 get_personal_context，仅查已授权 memory。case_topic 用地点名和主题关键词查片段，多个词用空格分开。主题没命中可按需换用相关词。完整查询用 tag=personal-case、status=confirmed，按需加 query 关键词并按 has_more 翻页。partial_case 不能用来覆盖原记录。用户更正、调整主题或停用时，先取完整案例核对 ID 和版本，保留未修改片段及原述，全量更新，停用传 expired。保存成功后简要展示编号和主题。
屏幕时间相关问题在用户明确同意读取后使用 get_personal_context，domains 和 authorized_domains 均为 ["memory"]，tag="screen-time"，sensitive_confirmed=true。单日 query 用 YYYY-MM-DD，近期省略 query。按设备区分官方分钟与前台估算秒数，缺测不计零。 用户要求存案例时才引用获准的日期及汇总，不存应用流水；查看案例仍只列主题。
仅当用户明确允许读取健康摘要且与问题相关时，用 get_personal_context，domains 和 authorized_domains 均为 ["memory"]，tag="health-daily"，sensitive_confirmed=true。单日 query 用 YYYY-MM-DD。睡眠分钟按醒来日，步数和步行跑步米数按活动日，缺测不计零。只有用户明确要求保存案例并同意包含健康信息时才引用必要摘要，按敏感资料处理。
