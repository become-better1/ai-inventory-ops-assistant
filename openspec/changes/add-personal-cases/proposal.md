## Why

一件事可以涉及多个主题，之后在其他场景中也可能有用。需要区分用户的原意和 AI 的解释。

## What Changes

明确要求保存时自动拆分主题，保留原述、用户观点和 AI 观点。允许纠正、停用，不要求评价成败。暂不自动统计个人规律。

## Capabilities

### Modified Capabilities

- `personal-associations`：按主题保存和检索个人案例片段。

## Impact

修改长期记忆载荷、两个工具的可选参数和指导，新增只读 search_cases 工具，无需迁移数据库。
