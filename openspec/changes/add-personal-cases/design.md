每个事件使用一条 memories 记录。content 保存原述，case_fragments 存放多主题片段，observation、user_view 和 ai_view 分开。标签 personal-case 由服务器补齐。沿用现有授权、版本、幂等、敏感信息控制与撤销。

search_cases 通过已有 memory 权限检查，限三条有效非敏感案例。AI 在对话中拆分并选择主题。case_topic 在分页前按主题或经历关键词匹配有效案例，仅投影相关片段，避免将其他经历带入回答。更正使用完整记录。主题措辞不同可能漏查，必要时换词检索。不自动生成跨案例关联。
