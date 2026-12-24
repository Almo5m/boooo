"""نسخة احتياطية لكل الجداول كملف JSON مضغوط، بتشتغل مع SQLite و Postgres."""
import datetime
import gzip
import json

from sqlalchemy import DateTime, text

from database import Base, engine


def export_backup() -> bytes:
    data = {}
    with engine.connect() as connection:
        for table in Base.metadata.sorted_tables:
            data[table.name] = [dict(row) for row in connection.execute(table.select()).mappings()]
    return gzip.compress(json.dumps(data, ensure_ascii=False, default=datetime.datetime.isoformat).encode())


def restore_backup(blob: bytes) -> int:
    """بترجّع النسخة في قاعدة بيانات فاضية بس، وبترجع عدد الصفوف."""
    data = json.loads(gzip.decompress(blob))
    restored = 0
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if connection.execute(table.select().limit(1)).first():
                raise RuntimeError(f"الجدول {table.name} مش فاضي. الاسترجاع بيتعمل في قاعدة بيانات جديدة بس.")
        for table in Base.metadata.sorted_tables:
            rows = data.get(table.name, [])
            date_columns = [c.name for c in table.columns if isinstance(c.type, DateTime)]
            for row in rows:
                for name in date_columns:
                    if row.get(name):
                        row[name] = datetime.datetime.fromisoformat(row[name])
            if not rows:
                continue
            connection.execute(table.insert(), rows)
            restored += len(rows)
            # Postgres مابيحركش العداد لما ندخل الآيديات بإيدنا
            if engine.dialect.name == "postgresql":
                connection.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                    f"(SELECT MAX(id) FROM {table.name}))"
                ))
    return restored
