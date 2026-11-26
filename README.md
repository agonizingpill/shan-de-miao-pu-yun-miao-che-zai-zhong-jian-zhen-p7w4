# 山地苗圃运苗车载重减振

岭雨苗木运输合作社的场内苗盘装车单。工作人员按架型称重、比较路线台架震动，并复核固定带后调度苗木车。

## 现场工作与联系人

模拟客户为岭雨苗木运输合作社。苗盘检尺、路线颠簸批、载重趋势、限载调度；架型固定带未检禁止派车。

- 车架与固定凭证 `truck_racks`，字段为 `rack_type`（架型）、`bay_count`（苗盘槽数）、`workshop_kg`（内部试车重量上限 kg）、`strap_mark`（本次检测凭证）、`strap_cycle`（当前检验班次）、`inspection`（检测状态）。模型约束位于 `backend/domain/truck_racks_model.py`，规则位于 `truck_racks_service.py`。
- 苗盘检尺 `plant_trays`，字段为 `rack_type`（适配架型）、`plants`（苗圃批名）、`trays`（盘数）、`tare_kg`（单盘皮重 kg）、`stock_kg`（单盘净重 kg）、`gross_kg`（总毛重 kg）、`stage`（备车状态）。模型约束位于 `backend/domain/plant_trays_model.py`，规则位于 `plant_trays_service.py`。
- 路段与振动簿 `road_observations`，字段为 `route`（场内路线）、`rack_type`（观测架型）、`load_kg`（实测载重 kg）、`rms`（台架 RMS 指标）、`sensor_ref`（试车记录号）、`verified`（数据复核）。模型约束位于 `backend/domain/road_observations_model.py`，规则位于 `road_observations_service.py`。
- 稳健载重建议 `load_advisories`，字段为 `truck`（参照车架）、`route`（场内路线）、`cycle`（适用班次）、`rms_goal`（合作社试车指标）、`ceiling_kg`（建议装载上限 kg）、`slope`（Theil–Sen 载重斜率）、`intercept`（截距，供派车振动预测）、`validation_mae`（末段验证 MAE）、`exclusion_count`（异动残差数）、`evidence_span`/`evidence_low`/`evidence_high`（训练重量区间 kg）、`token`（计算凭证）。模型约束位于 `backend/domain/load_advisories_model.py`，规则位于 `load_advisories_service.py`。
- 多车预排 `haul_plans` 与逐车明细 `haul_plan_items`。一车装不下时，按苗盘批、路线和班次预排多辆车；明细记录每辆车的整盘分配 `trays`、毛重 `load_kg` 和振动预测 `predicted_rms`，主表保存最颠车辆预测值 `worst_rms` 与待装原因 `reason`，状态在 `预排待确认/待装/已派车/整批交接` 间流转。模型约束位于 `backend/domain/haul_plans_model.py`，求解器位于 `haul_scheduler.py`，规则位于 `haul_plans_service.py`。
- 派车与卸苗回单 `haul_dispatches`，字段为 `truck`（车架）、`advisory`（签认建议）、`lot`（苗盘批号，一批可拆多车）、`plan`（所属多车预排，单车直派为空）、`strap_snapshot`（派车时固定带凭证）、`stage`（作业状态）、`receipt`（对方签收号）。模型约束位于 `backend/domain/haul_dispatches_model.py`，规则位于 `haul_dispatches_service.py`。

团队为模拟的12 人运输班，按车架和路线安排出圃苗盘。

装车单、路况口述和固定带复检由三个人分别记录。雨后颠簸读数拖偏平均值，车架换带容易漏验，限载纸条难反查到原苗盘批次。

上游是苗盘检尺和运输颠簸读数，司机签收限载调度和固定带核对凭证。

### 一天的业务操作

1. 07:40 从检尺记录读取香樟 LOT-QA 的 5 盘净重，每盘另加 2 kg 皮重，毛重 95 kg。
2. 08:20 从 EAST-REEF 模拟场内路线导入 SENS-QA，复核架型、称重和 RMS。
3. 09:10 在签认席对 TRUCK-23 复核模型斜率和留出误差，给 PM-02 班留下一条建议。
4. 10:00 尝试派车，发现固定带凭证处于待检；拒绝后苗盘仍可继续编排。
5. 10:30 负责人按横抽盘架为 PM-02 班签入 STRAP-23-PM02，验证超重苗盘仍不得派出。
6. 13:00 派出 95 kg 的 LOT-QA 后台架记录锁定。
7. 14:10 验证新撤销凭证禁止下一单；已完成的一趟保留原检测签注。收到 UNLOAD-018 后签回苗盘。
8. 15:00 对一车装不下的 LOT-QA（18 盘）按 EAST-REEF/PM-02 预排，系统在 TRUCK-24/28/29 间整盘均分并给出逐车预测 RMS；确认前若撤销其中一辆的固定带，确认时自动用余车重算，凑不齐则整批待装。
9. 16:00 两批同时抢同一批车架时，后确认的批次只用已回签释放的余车重算；预排内最后一车回签后整批才标记交接。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

打开 `http://127.0.0.1:18310`。FastAPI OpenAPI 在 `http://127.0.0.1:19310/docs`。
Compose 运行 Nginx、Python FastAPI、独立 Redis 消费进程、SQL 数据库和 Redis，SQL 与 Redis 使用命名卷。
本机开发时，在 Python 3.11 环境安装 `backend/requirements.txt` 后从 backend 目录运行 `uvicorn core.app:app`。须提供 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`，`SEED_DEMO` 控制演示初始化。

| 演示账号 | 权限 |
|---|---|
| operator@demo.test | 提交领域记录和计算请求 |
| reviewer@demo.test | 提交记录并执行有业务约束的复核操作 |
| viewer@demo.test | 浏览业务台账 |

三个本地演示账号均使用 `DemoC0de!2026`。角色在 `backend/core/roles.py` 和 `frontend/src/store.js` 中声明。计算状态在 worker、queueing、API 和同一前端 store 中使用。

SQL 实体与约束在 `backend/domain` 下维护。前端使用原生 ES modules。核心算子为 TheilSenRegressor。真实算法为 scikit-learn 的 TheilSenRegressor，固定随机种子 1086，按排序后每四条留出一条。载重建议仅在已观测训练范围和内部装备基准内插，偏差超稳健残差阈值仅提示核对。

种子为合作社内部模拟，振动与载重建议用于演示数据流程，不提供上路载重、固定带安装或车辆安全标准。当前只支持两个架型和两条模拟路线。撤销固定凭证拒绝后续派车，已出车凭证保留供回签追溯。

## 多车预排规则

一车装不下一个苗盘批时，`/haul_dispatches/plan-haul` 按选定路线与班次做预排（不锁定资源），`/haul_plans/confirm` 确认后才生成派车单并锁定苗盘：

1. 苗盘按整盘拆分，车架必须通过当班固定带复检（`inspection=有效` 且 `strap_cycle` 与班次一致），并持有同路线、同班次、同架型的签认建议。
2. 每辆车的盘数不超过 `bay_count` 槽位，毛重不超过 `min(签认 ceiling_kg, 试车 workshop_kg)`，且装载重量落在训练重量区间内才可插值预测。
3. 振动预测用签认模型 `rms = slope × load + intercept`；在全部可行整盘分配中取**最颠一辆车预测 RMS 最低**的方案（min-max），求解器结果经暴力枚举校验。
4. 确认时若固定带凭证失效或车辆被其他批占用，自动只用余车重算；余车凑不齐整批盘数则整批置为 `待装`，苗盘保持 `待装车` 可继续编排。
5. 车架卸苗回签（`sign-receipt`）后才释放再用；预排内最后一车回签，整批才转为 `整批交接`。
6. 派车页面的 `/haul_dispatches/board` 逐车展示当前盘数、毛重、预测 RMS 与占用状态。

## 页面与接口

| 业务任务 | FastAPI 路由 | 页面 |
|---|---|---|
| 车架与固定凭证 | `/truck_racks` /truck_racks/sign-strap，/truck_racks/withdraw-strap | `frontend/src/pages/truck_racks.js` |
| 苗盘检尺 | `/plant_trays` /plant_trays/measure-trays | `frontend/src/pages/plant_trays.js` |
| 路段与振动簿 | `/road_observations` /road_observations/record-run，/road_observations/verify-run | `frontend/src/pages/road_observations.js` |
| 稳健载重建议 | `/load_advisories` /load_advisories/fit-load，/load_advisories/confirm-load | `frontend/src/pages/load_advisories.js` |
| 多车预排与确认 | `/haul_plans`、/haul_dispatches/plan-haul、/haul_plans/confirm | `frontend/src/pages/haul_dispatches.js` |
| 派车、逐车台账与卸苗回单 | `/haul_dispatches`、/haul_dispatches/board、/haul_dispatches/plan-dispatch、/haul_dispatches/sign-receipt | `frontend/src/pages/haul_dispatches.js` |

无 Docker 时可用 SQLite + fakeredis 跑本地校验：`PYTHONPATH=.pydeps python3 tools/run_e2e.py`（41 项端到端检查）与 `python3 tools/check_optimizer.py`（min-max 暴力枚举校验）。

[MIT](LICENSE)
