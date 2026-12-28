# Tasks

## 1. 分离职责
- [x] 1.1 提取事务写入及撤销，移除计划预览对 service 私有类的依赖，运行计划、服务与订单测试。
- [x] 1.2 提取消费汇总，补测多币种、未知金额、未知币种、退款和转售净额。

## 2. 交付验证
- [x] 2.1 更新 README 的模块导航、规格与后续规划说明。
- [x] 2.2 运行 python -m unittest discover -q、python verify_local.py、python portfolio_demo.py 及 openspec validate --all --strict，核对接口和结构无变化。
