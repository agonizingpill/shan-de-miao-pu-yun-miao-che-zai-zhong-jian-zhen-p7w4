"""多车预排调度器。

苗盘按整盘拆分到多辆车，每辆车需同时满足：
  * 同架型、同路线、同班次存在已签认载重建议；
  * 固定带在当班复检有效；
  * 盘数不超过槽位，毛重不超过签认限载与试车重量，且落在训练重量区间内（可插值）。
在所有可行分配中，让最颠一辆车的预测 RMS 最低（min-max），并列时用最少车、字典序收敛。
"""
from sqlalchemy import select

from domain.haul_dispatches_model import haul_dispatches

EPS = 1e-9


def _evidence_bounds(advice):
    """训练重量区间；迁移的历史建议没有数值列时从区间字符串解析。"""
    if advice.get('evidence_low') is not None and advice.get('evidence_high') is not None:
        return float(advice['evidence_low']), float(advice['evidence_high'])
    low, high = advice['evidence_span'].split('–')
    return float(low), float(high)


def predict_rms(advice, load_kg):
    """在试车重量（训练区间）内用签认模型估计 RMS。"""
    low, high = _evidence_bounds(advice)
    if not (low - EPS <= load_kg <= high + EPS):
        return None
    intercept = advice['intercept'] if advice.get('intercept') is not None else 0.0
    # 统一舍入，避免 0.7240000000000001 这类浮点误差干扰阈值比较
    return round(advice['slope'] * load_kg + intercept, 9)


def _active_trucks(conn):
    """仍在外勤、未卸苗回签的车架，回签后才能再用。"""
    rows = conn.execute(
        select(haul_dispatches.c.truck).where(haul_dispatches.c.stage == '已派车')
    ).all()
    return {row[0] for row in rows}


def build_candidates(conn, lot, route, cycle, truck_rows, advice_rows):
    """汇总当前可参与预排的车辆及其每盘粒度的可行装载能力。"""
    per_tray = lot['gross_kg'] / lot['trays']
    occupied = _active_trucks(conn)
    candidates = []
    for truck in truck_rows:
        if truck['code'] in occupied:
            continue
        if truck['rack_type'] != lot['rack_type']:
            continue
        if truck['inspection'] != '有效' or truck['strap_cycle'] != cycle:
            continue
        # 一辆车在同路线/班次可能有多条建议，取限载更宽的一条
        matches = [a for a in advice_rows
                   if a['truck'] == truck['code'] and a['route'] == route and a['cycle'] == cycle]
        if not matches:
            continue
        advice = max(matches, key=lambda a: (a['ceiling_kg'], a['code']))
        low, high = _evidence_bounds(advice)
        load_limit = min(advice['ceiling_kg'], truck['workshop_kg'])
        max_by_bay = min(lot['trays'], truck['bay_count'])
        max_by_load = int(load_limit / per_tray + EPS)
        max_n = max(0, min(max_by_bay, max_by_load))
        # 训练下界决定该车最少要装几盘才有有效预测（低于下界不可插值）
        min_n = int(-(-low // per_tray))  # ceil(low / per_tray)
        if max_n == 0 or min_n > max_n:
            continue
        candidates.append({
            'truck': truck['code'], 'advisory': advice, 'min_n': min_n,
            'max_n': max_n, 'per_tray': per_tray,
        })
    return candidates


def _cap(candidate, rms_limit):
    """在预测 RMS 不超过阈值时，该车最多能装几盘（满足下界与限载）。"""
    advice, per_tray = candidate['advisory'], candidate['per_tray']
    load_cap = (rms_limit - (advice.get('intercept') or 0.0)) / advice['slope']
    n_by_rms = int(load_cap / per_tray + EPS)
    return max(0, min(candidate['max_n'], n_by_rms))


def _subset_feasible(caps, mins, trays):
    """是否存在一组启用车辆，使其 [min_n, cap] 容量区间能恰好覆盖 trays 盘。"""
    reachable = {0}
    for cap, min_n in zip(caps, mins):
        if cap < min_n:
            continue
        reachable |= {total + size for total in reachable
                      for size in range(min_n, cap + 1)}
    return trays in reachable


def _allocate(candidates, trays, rms_limit):
    """给定 RMS 阈值能否装下全部盘；能则返回每车盘数，否则 None。

    每辆车要么不装，要么达到 min_n（训练下界），避免出现低于可插值区间的装载。
    可行性先做子集容量判定，构造时已启用车辆优先加仓、满了才开新车，避免贪心死路。
    """
    caps = [_cap(c, rms_limit) for c in candidates]
    mins = [c['min_n'] for c in candidates]
    if sum(caps) < trays or not _subset_feasible(caps, mins, trays):
        return None
    allocation = [0] * len(candidates)
    remaining = trays

    def can_add(i):
        n = allocation[i]
        if n == 0 or n >= caps[i]:
            return False
        next_load = (n + 1) * candidates[i]['per_tray']
        rms = predict_rms(candidates[i]['advisory'], next_load)
        return rms is not None and rms <= rms_limit + EPS

    while remaining:
        addable = [i for i in range(len(candidates)) if can_add(i)]
        if addable:
            # 加仓优先：选加一盘后预测 RMS 最低的车
            i = min(addable, key=lambda j: (
                predict_rms(candidates[j]['advisory'],
                            (allocation[j] + 1) * candidates[j]['per_tray']),
                candidates[j]['truck']))
            allocation[i] += 1
            remaining -= 1
            continue
        # 没有可加仓的车，才启用一辆满足最小装载量的新车
        openings = []
        for i, candidate in enumerate(candidates):
            if allocation[i] != 0 or candidate['min_n'] > remaining or candidate['min_n'] > caps[i]:
                continue
            load = candidate['min_n'] * candidate['per_tray']
            rms = predict_rms(candidate['advisory'], load)
            if rms is not None and rms <= rms_limit + EPS:
                openings.append((rms, load, candidate['truck'], i))
        if not openings:
            return None
        _, _, _, i = min(openings)
        allocation[i] += candidates[i]['min_n']
        remaining -= candidates[i]['min_n']
    return allocation


def solve(conn, lot, route, cycle, truck_rows, advice_rows):
    """返回 (feasible, items, worst_or_reason)。

    items 为每车 {truck, advisory, trays, load_kg, predicted_rms}；
    不可行时第三项为整批待装的原因。
    """
    candidates = build_candidates(conn, lot, route, cycle, truck_rows, advice_rows)
    if not candidates:
        return False, [], '没有同架型且当班固定带复检有效、并持有本路线签认建议的余车'
    # 可行 RMS 阈值只可能落在某个候选装载点的预测值上
    thresholds = set()
    for c in candidates:
        for n in range(c['min_n'], c['max_n'] + 1):
            rms = predict_rms(c['advisory'], n * c['per_tray'])
            if rms is not None:
                thresholds.add(round(rms, 9))
    feasible_levels = sorted(t for t in thresholds
                             if (allocation := _allocate(candidates, lot['trays'], t)) is not None)
    if not feasible_levels:
        total_cap = sum(c['max_n'] for c in candidates)
        if total_cap < lot['trays']:
            return False, [], f'余车合计可装 {total_cap} 盘，凑不齐 {lot["trays"]} 盘，整批待装'
        return False, [], '余车在训练重量区间内无法凑齐整批盘数，整批待装'
    best_limit = feasible_levels[0]
    allocation = _allocate(candidates, lot['trays'], best_limit)
    items = []
    for c, n in zip(candidates, allocation):
        if n == 0:
            continue
        load_kg = round(n * c['per_tray'], 3)
        rms = predict_rms(c['advisory'], load_kg)
        items.append({'truck': c['truck'], 'advisory': c['advisory']['code'],
                      'trays': n, 'load_kg': load_kg,
                      'predicted_rms': round(rms, 6)})
    worst = round(max(item['predicted_rms'] for item in items), 6)
    return True, sorted(items, key=lambda x: x['truck']), worst
