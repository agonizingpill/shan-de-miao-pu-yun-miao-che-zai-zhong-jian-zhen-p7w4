"""调度器 min-max 最优性的暴力枚举校验。"""
import os
import sys

sys.path.insert(0, '/workspace/.pydeps')
sys.path.insert(0, '/workspace/backend')

os.environ.setdefault('DATABASE_URL', 'sqlite:////tmp/haul_optcheck.db')
os.environ.setdefault('REDIS_URL', 'redis://unused:6379/0')
os.environ.setdefault('JWT_SECRET', 'test-secret')
os.environ.setdefault('SEED_DEMO', 'false')

if os.path.exists('/tmp/haul_optcheck.db'):
    os.remove('/tmp/haul_optcheck.db')

import fakeredis
import core.queueing as queueing
queueing.broker = fakeredis.FakeRedis(decode_responses=True)

from fastapi.testclient import TestClient  # noqa: E402
from core.app import app  # noqa: E402
from core.db import transaction  # noqa: E402
from core.records import get, scan  # noqa: E402
from domain import haul_scheduler as hs  # noqa: E402
from domain.truck_racks_model import truck_racks  # noqa: E402
from domain.load_advisories_model import load_advisories  # noqa: E402
from domain.plant_trays_model import plant_trays  # noqa: E402
from domain.haul_dispatches_model import haul_dispatches  # noqa: E402
from scripts.seed_demo import seed  # noqa: E402

with TestClient(app):
    seed()
    with transaction() as conn:
        lot = get(conn, plant_trays, 'LOT-QA')
        truck_rows = scan(conn, truck_racks)
        advice_rows = scan(conn, load_advisories)
        candidates = hs.build_candidates(conn, lot, 'EAST-REEF', 'PM-02',
                                         truck_rows, advice_rows)
        _, items, solver_worst = hs.solve(conn, lot, 'EAST-REEF', 'PM-02',
                                          truck_rows, advice_rows)

        # 暴力枚举全部整盘分配，求理论最小最大 RMS
        brute_worst = None
        ranges = [range(0, c['max_n'] + 1) for c in candidates]
        from itertools import product
        for counts in product(*ranges):
            if sum(counts) != lot['trays']:
                continue
            rms_values = []
            valid = True
            for candidate, n in zip(candidates, counts):
                if n == 0:
                    continue
                if n < candidate['min_n']:
                    valid = False
                    break
                rms = hs.predict_rms(candidate['advisory'],
                                     n * candidate['per_tray'])
                if rms is None:
                    valid = False
                    break
                rms_values.append(rms)
            if valid and rms_values:
                w = max(rms_values)
                brute_worst = w if brute_worst is None else min(brute_worst, w)

        assert abs(solver_worst - round(brute_worst, 6)) < 1e-9, \
            f'调度器 {solver_worst} 不是最优，理论最优 {brute_worst}'
        print(f'最优性通过：调度器最颠 RMS {solver_worst} == 暴力枚举最优 {round(brute_worst, 6)}')
        print('分配：', [(i['truck'], i['trays'], i['predicted_rms']) for i in items])

        # 全部占用后必须无可用余车
        advice_by_truck = {a['truck']: a['code'] for a in advice_rows}
        for code in ('TRUCK-24', 'TRUCK-28', 'TRUCK-29'):
            conn.execute(haul_dispatches.insert().values(
                code='OCC-' + code, truck=code, advisory=advice_by_truck[code],
                lot='LOT-04', plan=None, strap_snapshot='X',
                stage='已派车', receipt=None))
        feasible, _, reason = hs.solve(
            conn, lot, 'EAST-REEF', 'PM-02',
            scan(conn, truck_racks), scan(conn, load_advisories))
        assert not feasible
        print('占用排除通过：', reason)
print('全部优化器校验通过')
