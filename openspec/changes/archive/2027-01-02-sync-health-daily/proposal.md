# Proposal

## Why
复盘晚睡或调整成长目标时，用户希望把睡眠和活动记录与个人感受对照。按日查看摘要可以减少手动录入，同时保留用户对敏感数据的选择权。

## What Changes
从 Mac 端读取 Health Auto Export 的日汇总，去重并加密投递。生活助手按独立授权查询，区分未结束的日期、缺测和真实零值。

## Capabilities

### New Capabilities
无。

### Modified Capabilities
- `personal-context` 增加按日期查看 Apple 健康摘要的规则。

## Impact
仅同步日期、睡眠总分钟、步数和步行跑步距离米数。原始文件、心率、睡眠阶段及路线留在本地。读取不自动改变目标、案例或复盘记录。
