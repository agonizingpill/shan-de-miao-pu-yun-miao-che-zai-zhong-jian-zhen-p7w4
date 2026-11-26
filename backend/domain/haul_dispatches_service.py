from sqlalchemy import select

from core.records import get, insert, need, scan, update
from domain.haul_scheduler import predict_rms
from domain.truck_racks_model import truck_racks
from domain.plant_trays_model import plant_trays
from domain.load_advisories_model import load_advisories
from domain.haul_dispatches_model import haul_dispatches
from domain.haul_plans_model import haul_plan_items, haul_plans


def plan_dispatch(conn, user, data):
    truck = get(conn, truck_racks, data.truck, lock=True)
    group = get(conn, plant_trays, data.lot, lock=True)
    advice = get(conn, load_advisories, data.advisory)
    need(advice['truck'] == data.truck, '选择的载重建议属于另一辆车')
    need(group['stage'] == '待装车', '本批苗盘已被其他派车锁定')
    need(group['rack_type'] == truck['rack_type'], '苗盘与车架类型不相容')
    need(truck['inspection'] == '有效' and truck['strap_cycle'] == advice['cycle'],
         '本车架本班次的固定带未复检，苗盘保持待装车')
    need(group['trays'] <= truck['bay_count'], '当前车架没有足够的苗盘槽位')
    need(group['gross_kg'] <= min(advice['ceiling_kg'],truck['workshop_kg']),
         '苗盘毛重超出已签认的场内装载建议')
    row = insert(conn, haul_dispatches, **data.model_dump(), plan=None,
        strap_snapshot=truck['strap_mark'], stage='已派车', receipt=None)
    update(conn, plant_trays, data.lot, stage='已装车')
    return row


def sign_receipt(conn, user, data):
    row = get(conn, haul_dispatches, data.dispatch, lock=True)
    need(row['stage'] == '已派车', '本派车已经签收')
    need(data.receipt.startswith('UNLOAD-'), '缺少下游卸苗人提供的签收号')
    get(conn, plant_trays, row['lot'], lock=True)
    update(conn, plant_trays, row['lot'], stage='已交接')
    output = update(conn, haul_dispatches, data.dispatch, receipt=data.receipt, stage='卸苗回签')
    if row['plan'] is not None:
        _close_plan_if_done(conn, row['plan'])
    return output


def _close_plan_if_done(conn, plan_code):
    """最后一车回签才算整批交接。"""
    pending = conn.execute(
        select(haul_dispatches.c.code).where(
            haul_dispatches.c.plan == plan_code, haul_dispatches.c.stage == '已派车')
    ).first()
    if pending is None:
        plan = get(conn, haul_plans, plan_code, lock=True)
        if plan['stage'] != '整批交接':
            update(conn, haul_plans, plan_code, stage='整批交接')


def dispatch_board(conn):
    """派车页面台账：各车架当前盘数、载重与振动预测，以及占用状态。"""
    trucks = {row['code']: row for row in scan(conn, truck_racks)}
    advices = {row['code']: row for row in scan(conn, load_advisories)}
    lots = {row['code']: row for row in scan(conn, plant_trays)}
    board = []
    for code, truck in trucks.items():
        active = conn.execute(select(haul_dispatches).where(
            haul_dispatches.c.truck == code,
            haul_dispatches.c.stage == '已派车')).mappings().first()
        entry = {'truck': code, 'rack_type': truck['rack_type'],
                 'inspection': truck['inspection'], 'strap_cycle': truck['strap_cycle'],
                 'stage': '空闲可用' if active is None else '在外勤待回签',
                 'trays': 0, 'load_kg': None, 'predicted_rms': None,
                 'route': None, 'cycle': None, 'dispatch': None, 'lot': None}
        if active is not None:
            active = dict(active)
            planned = conn.execute(select(haul_plan_items).where(
                haul_plan_items.c.plan == active['plan'],
                haul_plan_items.c.truck == code)).mappings().first()
            advice = advices[active['advisory']]
            entry.update(dispatch=active['code'], lot=active['lot'],
                         route=advice['route'], cycle=advice['cycle'])
            if planned is not None:
                entry.update(trays=planned['trays'], load_kg=planned['load_kg'],
                             predicted_rms=planned['predicted_rms'])
            else:
                lot = lots[active['lot']]
                rms = predict_rms(advice, lot['gross_kg'])
                entry.update(trays=lot['trays'], load_kg=lot['gross_kg'],
                             predicted_rms=None if rms is None else round(rms, 6))
        board.append(entry)
    return sorted(board, key=lambda row: row['truck'])
