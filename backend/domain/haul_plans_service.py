from sqlalchemy import select

from core.records import get, insert, need, scan, update
from domain.haul_rules import cycle_name, route_name
from domain.haul_scheduler import solve
from domain.load_advisories_model import load_advisories
from domain.plant_trays_model import plant_trays
from domain.truck_racks_model import truck_racks
from domain.haul_dispatches_model import haul_dispatches
from domain.haul_plans_model import haul_plan_items, haul_plans


def _run_solver(conn, lot, route, cycle):
    truck_rows = scan(conn, truck_racks)
    advice_rows = scan(conn, load_advisories)
    return solve(conn, lot, route, cycle, truck_rows, advice_rows)


def _replace_items(conn, plan_code, items):
    conn.execute(haul_plan_items.delete().where(haul_plan_items.c.plan == plan_code))
    for item in items:
        conn.execute(haul_plan_items.insert().values(plan=plan_code, **item))


def plan_haul(conn, user, data):
    """预排：不锁定任何资源，仅按当前台账给出多车方案；凑不齐则整批待装。"""
    route, cycle = route_name(data.route), cycle_name(data.cycle)
    lot = get(conn, plant_trays, data.lot, lock=True)
    need(lot['stage'] != '已交接', '本批苗盘已完成交接，不能再预排')
    feasible, items, worst_or_reason = _run_solver(conn, lot, route, cycle)
    if feasible:
        row = insert(conn, haul_plans, code=data.code, lot=data.lot, route=route, cycle=cycle,
                     stage='预排待确认', truck_count=len(items), tray_total=lot['trays'],
                     worst_rms=worst_or_reason, reason=None)
    else:
        row = insert(conn, haul_plans, code=data.code, lot=data.lot, route=route, cycle=cycle,
                     stage='待装', truck_count=0, tray_total=lot['trays'],
                     worst_rms=None, reason=worst_or_reason)
    _replace_items(conn, data.code, items)
    return _detail(conn, row)


def confirm_plan(conn, user, data):
    """确认：固定带凭证失效/车辆被占用时用余车重算，凑不齐整批待装。"""
    plan = get(conn, haul_plans, data.plan, lock=True)
    lot = get(conn, plant_trays, plan['lot'], lock=True)
    need(plan['stage'] in ('预排待确认', '待装'), '该预排已确认或已交接，不能重复确认')
    need(lot['stage'] != '已交接', '本批苗盘已完成交接')
    # 按车架号顺序加锁，避免两批同时确认抢同一车架时死锁
    for truck in sorted(scan(conn, truck_racks), key=lambda row: row['code']):
        get(conn, truck_racks, truck['code'], lock=True)

    feasible, items, worst_or_reason = _run_solver(conn, lot, plan['route'], plan['cycle'])
    if not feasible:
        _replace_items(conn, data.plan, [])
        update(conn, haul_plans, data.plan, stage='待装', truck_count=0,
               worst_rms=None, reason=worst_or_reason)
        return _detail(conn, get(conn, haul_plans, data.plan))

    _replace_items(conn, data.plan, items)
    for index, item in enumerate(items, start=1):
        truck = get(conn, truck_racks, item['truck'])
        dispatch_code = f'{data.plan}-T{index:02d}'
        conn.execute(haul_dispatches.insert().values(
            code=dispatch_code, truck=item['truck'], advisory=item['advisory'],
            lot=plan['lot'], plan=data.plan, strap_snapshot=truck['strap_mark'],
            stage='已派车', receipt=None))
    update(conn, plant_trays, plan['lot'], stage='已装车')
    update(conn, haul_plans, data.plan, stage='已派车', truck_count=len(items),
           worst_rms=worst_or_reason, reason=None)
    return _detail(conn, get(conn, haul_plans, data.plan))


def _detail(conn, plan_row):
    items = [dict(row) for row in conn.execute(
        select(haul_plan_items).where(haul_plan_items.c.plan == plan_row['code'])
        .order_by(haul_plan_items.c.truck)).mappings()]
    return {**plan_row, 'items': items}


def list_plans(conn):
    plans = scan(conn, haul_plans)
    return [_detail(conn, plan) for plan in plans]
