from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Integer, String, Table

from core.db import metadata


# 多车预排：一车装不下的苗盘批，按路线/班次预排多辆车
haul_plans = Table('haul_plans', metadata,
    Column('code', String(64), primary_key=True),
    Column('lot', String(160), ForeignKey('plant_trays.code'), nullable=False),
    Column('route', String(160), nullable=False),
    Column('cycle', String(160), nullable=False),
    Column('stage', String(160), nullable=False),
    Column('truck_count', Integer, nullable=False),
    Column('tray_total', Integer, nullable=False),
    Column('worst_rms', Float, nullable=True),
    Column('reason', String(240), nullable=True),
    CheckConstraint("stage IN ('预排待确认','待装','已派车','整批交接')"),
    CheckConstraint('truck_count >= 0'),
    CheckConstraint('tray_total >= 0'),
)

# 预排内每辆车的整盘分配与振动预测（派车页面逐车展示）
haul_plan_items = Table('haul_plan_items', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('plan', String(64), ForeignKey('haul_plans.code'), nullable=False),
    Column('truck', String(160), ForeignKey('truck_racks.code'), nullable=False),
    Column('advisory', String(160), ForeignKey('load_advisories.code'), nullable=False),
    Column('trays', Integer, nullable=False),
    Column('load_kg', Float, nullable=False),
    Column('predicted_rms', Float, nullable=False),
    CheckConstraint('trays >= 0'),
    CheckConstraint('load_kg >= 0'),
    CheckConstraint('predicted_rms >= 0'),
)
