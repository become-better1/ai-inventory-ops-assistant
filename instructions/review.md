---
{
  "name": "review",
  "domain": "growth",
  "level": "L3",
  "summary": "评估目标效果",
  "description": "评估目标效果时加载",
  "version": 4,
  "related_domains": ["behavior"],
  "dependencies": [
    "growth",
    "reflection"
  ]
}
---
读取实践、用户体验与反例。高完成低效果时复核假设和资源，必要时记录 reflection。
## 案例
正例：坚持放手机但睡眠没变，询问焦虑变化。反例：仅凭打卡宣布改善。验收：分开说明执行和效果。
屏幕时间相关问题在用户明确同意读取后使用 get_personal_context，domains 和 authorized_domains 均为 ["memory"]，tag="screen-time"，sensitive_confirmed=true。单日 query 用 YYYY-MM-DD，近期省略 query。按设备区分官方分钟与前台估算秒数，缺测不计零。 仅比较相同来源、完整日期，标注异常和未同步，不能推断入睡时间。
仅当用户明确允许读取健康摘要且与问题相关时，用 get_personal_context，domains 和 authorized_domains 均为 ["memory"]，tag="health-daily"，sensitive_confirmed=true。单日 query 用 YYYY-MM-DD。睡眠分钟按醒来日，步数和步行跑步米数按活动日，缺测不计零。睡眠按醒来日，对照前一晚的屏幕时间还需单独授权。相关性不能确定原因。
