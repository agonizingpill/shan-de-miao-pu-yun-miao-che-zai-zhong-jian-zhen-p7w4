"""端到端验证：SQLite + fakeredis，无需 docker。运行：
PYTHONPATH=/workspace/.pydeps python3 -I /workspace/tools/run_e2e.py
"""
import os
import sys

sys.path.insert(0, '/workspace/backend')

os.environ.setdefault('DATABASE_URL', 'sqlite:////tmp/haul_e2e.db')
os.environ.setdefault('REDIS_URL', 'redis://unused:6379/0')
os.environ.setdefault('JWT_SECRET', 'test-secret')
os.environ.setdefault('SEED_DEMO', 'false')

import fakeredis
import core.queueing as queueing
queueing.broker = fakeredis.FakeRedis(decode_responses=True)

# 记录所有 HTTP 调用的结果
from fastapi.testclient import TestClient  # noqa: E402

if os.path.exists('/tmp/haul_e2e.db'):
    os.remove('/tmp/haul_e2e.db')

from core.app import app  # noqa: E402
from core.db import engine, transaction  # noqa: E402
from core.migrate import migrate  # noqa: E402
from domain.demo import FIXTURES  # noqa: E402
from scripts.seed_demo import seed  # noqa: E402

# worker 模块也要用同一个 fake redis
import core.worker as worker  # noqa: E402
worker.broker = queueing.broker

passed = []
def check(name, condition, detail=''):
    assert condition, f'{name} 失败: {detail}'
    passed.append(name)

with TestClient(app) as client:
    seed()
    # 迁移在 lifespan 已执行；再跑一次验证幂等
    migrate()

    login = client.post('/auth/login', json={'email': 'reviewer@demo.test',
                                              'password': 'DemoC0de!2026'}).json()
    headers = {'Authorization': 'Bearer ' + login['token']}

    def post(path, payload):
        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 200, (path, response.status_code, response.text)
        return response.json()

    def get(path):
        response = client.get(path, headers=headers)
        assert response.status_code == 200, (path, response.status_code, response.text)
        return response.json()

    # 1. LOT-QA 18 盘预排 PM-02：TRUCK-24/28/29 全部可用，最优为均分 6/6/6
    plan = post('/haul_dispatches/plan-haul',
                {'code': 'PLAN-QA', 'lot': 'LOT-QA', 'route': 'EAST-REEF', 'cycle': 'PM-02'})
    check('预排可行', plan['stage'] == '预排待确认', plan['stage'])
    check('预排用三辆车', plan['truck_count'] == 3, plan)
    check('整盘总数 18', sum(item['trays'] for item in plan['items']) == 18)
    check('各车不超槽位', all(item['trays'] <= 10 for item in plan['items']))
    loads = {item['truck']: item for item in plan['items']}
    check('分配为 6/6/6', sorted(i['trays'] for i in plan['items']) == [6, 6, 6], plan['items'])
    # 每车毛重不超签认限载与试车重量
    advices = {row['code']: row for row in get('/load_advisories')}
    trucks = {row['code']: row for row in get('/truck_racks')}
    for item in plan['items']:
        adv = advices[item['advisory']]
        check(f"{item['truck']} 限载", item['load_kg'] <= min(adv['ceiling_kg'],
              trucks[item['truck']]['workshop_kg']), item)
        check(f"{item['truck']} 预测在训练区间",
              adv['evidence_low'] <= item['load_kg'] <= adv['evidence_high'], item)
    expected_rms = round(0.004 * 96 + 0.34, 6)
    check('最颠预测值最低(均分)', plan['worst_rms'] == expected_rms,
          (plan['worst_rms'], expected_rms))
    check('逐车预测值一致', all(i['predicted_rms'] == expected_rms for i in plan['items']))

    # 2. 确认前撤销 TRUCK-29 固定带 → 确认时用余车（24/28）重算，仍装得下
    post('/truck_racks/withdraw-strap', {'truck': 'TRUCK-29', 'strap_mark': 'STRAP-029-PM02'})
    confirmed = post('/haul_plans/confirm', {'plan': 'PLAN-QA'})
    check('凭证失效后用余车重算', confirmed['stage'] == '已派车', confirmed)
    used = {item['truck'] for item in confirmed['items']}
    check('失效车辆被排除', 'TRUCK-29' not in used and used == {'TRUCK-24', 'TRUCK-28'}, used)
    check('重算仍为整盘 18', sum(i['trays'] for i in confirmed['items']) == 18)
    check('重算最颠预测值', confirmed['worst_rms'] == 0.98, confirmed['worst_rms'])
    check('重算逐车不超槽位',
          all(i['trays'] <= trucks[i['truck']]['bay_count'] for i in confirmed['items']))
    dispatches = get('/haul_dispatches')
    check('重算生成两张派车单',
          sorted(d['code'] for d in dispatches if d['lot'] == 'LOT-QA')
          == ['PLAN-QA-T01', 'PLAN-QA-T02'])
    lots = {row['code']: row for row in get('/plant_trays')}
    check('确认后苗盘锁定', lots['LOT-QA']['stage'] == '已装车')

    # 3. 两批抢同一车架：LOT-QB 预排时三辆 PM-02 车里两辆在外勤、29 凭证失效 → 整批待装
    conflict = post('/haul_dispatches/plan-haul',
                    {'code': 'PLAN-QB', 'lot': 'LOT-QB', 'route': 'EAST-REEF', 'cycle': 'PM-02'})
    check('无可用余车整批待装',
          conflict['stage'] == '待装' and conflict['truck_count'] == 0, conflict)
    check('待装原因已记录', conflict['reason'], conflict)
    conflict2 = post('/haul_plans/confirm', {'plan': 'PLAN-QB'})
    check('确认仍待装', conflict2['stage'] == '待装', conflict2)
    lots = {row['code']: row for row in get('/plant_trays')}
    check('待装苗盘仍可编排', lots['LOT-QB']['stage'] == '待装车', lots['LOT-QB'])

    # 4. 派车台账：各车盘数与预测值可查，外勤/空闲状态正确
    board = {row['truck']: row for row in get('/haul_dispatches/board')}
    qa_items = {item['truck']: item for item in confirmed['items']}
    for truck in ('TRUCK-24', 'TRUCK-28'):
        check(f'{truck} 台账盘数', board[truck]['trays'] == qa_items[truck]['trays'], board[truck])
        check(f'{truck} 台账预测值',
              board[truck]['predicted_rms'] == qa_items[truck]['predicted_rms'], board[truck])
        check(f'{truck} 在外勤', board[truck]['stage'] == '在外勤待回签', board[truck])
    check('失效车不参与且空闲', board['TRUCK-29']['stage'] == '空闲可用'
          and board['TRUCK-29']['predicted_rms'] is None, board['TRUCK-29'])
    check('待检车不参与', board['TRUCK-23']['stage'] == '空闲可用'
          and board['TRUCK-23']['predicted_rms'] is None, board['TRUCK-23'])

    # 5. 第一车回签后预排仍未交接；回签车架释放，LOT-QB 单车仍凑不齐 14 盘
    post('/haul_dispatches/sign-receipt',
         {'dispatch': 'PLAN-QA-T01', 'receipt': 'UNLOAD-101'})
    plans = {row['code']: row for row in get('/haul_plans')}
    check('部分回签不算交接', plans['PLAN-QA']['stage'] == '已派车', plans['PLAN-QA'])
    board = {row['truck']: row for row in get('/haul_dispatches/board')}
    check('回签车架释放', board['TRUCK-24']['stage'] == '空闲可用'
          and board['TRUCK-24']['trays'] == 0, board['TRUCK-24'])
    retry = post('/haul_plans/confirm', {'plan': 'PLAN-QB'})
    check('单车余量不足仍待装', retry['stage'] == '待装', retry)

    # 最后一车回签才算整批交接；之后三辆可用车释放，LOT-QB 用余车重算成功
    post('/haul_dispatches/sign-receipt',
         {'dispatch': 'PLAN-QA-T02', 'receipt': 'UNLOAD-102'})
    plans = {row['code']: row for row in get('/haul_plans')}
    check('最后一车回签整批交接', plans['PLAN-QA']['stage'] == '整批交接', plans['PLAN-QA'])
    lots = {row['code']: row for row in get('/plant_trays')}
    check('苗盘已交接', lots['LOT-QA']['stage'] == '已交接')

    # 恢复 TRUCK-29 复检，三车齐备后 LOT-QB 重算成功（后确认者用余车）
    post('/truck_racks/sign-strap', {'truck': 'TRUCK-29', 'rack_type': '横抽盘架',
                                     'strap_mark': 'STRAP-029-PM02', 'cycle': 'PM-02'})
    final = post('/haul_plans/confirm', {'plan': 'PLAN-QB'})
    check('余车释放后重算成功', final['stage'] == '已派车' and final['truck_count'] == 3, final)
    check('QB 整盘总数 14', sum(i['trays'] for i in final['items']) == 14, final['items'])
    qb_worst = max(i['predicted_rms'] for i in final['items'])
    check('QB 最颠预测值已存', final['worst_rms'] == qb_worst, final)
    board = {row['truck']: row for row in get('/haul_dispatches/board')}
    check('台账反映 QB 盘数',
          sum(board[t]['trays'] for t in ('TRUCK-24', 'TRUCK-28', 'TRUCK-29')) == 14)

print(f'\n全部 {len(passed)} 项检查通过：')
for name in passed:
    print(' -', name)
