"""轻量幂等迁移：演示库随应用启动自动演进，不引入额外迁移框架。"""
from sqlalchemy import inspect, text

from core.db import engine


def _column_names(conn, table):
    return {column['name'] for column in inspect(conn).get_columns(table)}


def _add_columns(conn, table, columns):
    existing = _column_names(conn, table)
    for name, ddl in columns:
        if name not in existing:
            conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))


def migrate():
    with engine.begin() as conn:
        # 历史 load_advisories 补齐振动预测所需参数
        _add_columns(conn, 'load_advisories', [
            ('intercept', 'FLOAT'),
            ('evidence_low', 'FLOAT'),
            ('evidence_high', 'FLOAT'),
        ])
        # 旧库 haul_dispatches：lot 不再唯一（一批可拆多车），并关联预排
        if 'haul_dispatches' in inspect(conn).get_table_names():
            _add_columns(conn, 'haul_dispatches', [('plan', 'VARCHAR(64)')])
            if engine.dialect.name == 'postgresql':
                conn.execute(text("""
                    DO $$ BEGIN
                        IF EXISTS (SELECT 1 FROM pg_constraint
                                   WHERE conname = 'haul_dispatches_lot_key') THEN
                            ALTER TABLE haul_dispatches DROP CONSTRAINT haul_dispatches_lot_key;
                        END IF;
                    END $$;
                """))
            else:
                # SQLite 等：列级 UNIQUE 会生成 sqlite_autoindex，无法直接删除，
                # 本地演示库均为按新模型新建的库，这里只处理显式命名的唯一索引
                for index in inspect(conn).get_unique_constraints('haul_dispatches'):
                    if index['column_names'] == ['lot'] and not index['name'].startswith('sqlite_autoindex'):
                        conn.execute(text(
                            f"DROP INDEX IF EXISTS {index['name']}"))
            # 历史建议从区间字符串回填数值边界，截距缺失时按 0 保守处理
            rows = conn.execute(text(
                "SELECT code, evidence_span, intercept, evidence_low, evidence_high "
                "FROM load_advisories")).all()
            for code, span, intercept, low, high in rows:
                if low is None or high is None:
                    left, right = span.split('–')
                    conn.execute(text(
                        "UPDATE load_advisories SET evidence_low=:low, evidence_high=:high "
                        "WHERE code=:code"), {'low': float(left), 'high': float(right), 'code': code})
                if intercept is None:
                    conn.execute(text(
                        "UPDATE load_advisories SET intercept=0.0 WHERE code=:code"), {'code': code})
