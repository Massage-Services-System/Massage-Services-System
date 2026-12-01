"""Idempotent SQLite upgrade; preserves appointments and backs up existing databases."""
import datetime as dt
import json
import sqlite3
from pathlib import Path
from sqlalchemy import inspect, text


def migrate(engine):
    from .models import Base
    old_tables = set(inspect(engine).get_table_names())
    if engine.dialect.name == 'sqlite' and 'bookings' in old_tables:
        existing = {c['name'] for c in inspect(engine).get_columns('bookings')}
        path = engine.url.database
        therapist_columns = {c['name'] for c in inspect(engine).get_columns('therapists')}
        if ('zones_json' not in existing or 'photo_url' not in therapist_columns or 'owner_credentials' not in old_tables) and path and path != ':memory:':
            backup = Path(str(path) + '.before-admin-' + dt.datetime.now().strftime('%Y%m%d%H%M%S') + '.bak')
            with sqlite3.connect(path) as source, sqlite3.connect(backup) as target:
                source.backup(target)
    Base.metadata.create_all(engine)
    additions = {
        'notification_outbox': {'attempts': 'INTEGER NOT NULL DEFAULT 0', 'retry_after': 'INTEGER NOT NULL DEFAULT 0'},
        'therapists': {'photo_url': "TEXT NOT NULL DEFAULT ''", 'active': 'BOOLEAN NOT NULL DEFAULT 1'},
        'work_schedules': {'enabled': 'BOOLEAN NOT NULL DEFAULT 1'},
        'zones': {'duration_minutes': 'INTEGER NOT NULL DEFAULT 10', 'active': 'BOOLEAN NOT NULL DEFAULT 1', 'sort_order': 'INTEGER NOT NULL DEFAULT 0'},
        'services': {'active': 'BOOLEAN NOT NULL DEFAULT 1', 'is_custom': 'BOOLEAN NOT NULL DEFAULT 0'},
        'bookings': {'zones_json': "TEXT NOT NULL DEFAULT '[]'", 'service_name': "TEXT NOT NULL DEFAULT ''"},
    }
    with engine.begin() as db:
        for table, columns in additions.items():
            existing = {c['name'] for c in inspect(db).get_columns(table)}
            for name, declaration in columns.items():
                if name not in existing:
                    db.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {declaration}'))
        db.execute(text("UPDATE bookings SET service_name=(SELECT name FROM services WHERE services.id=bookings.service_id) WHERE service_name=''"))
        upgraded = db.execute(text("SELECT value FROM salon_settings WHERE key='schema_version'")).scalar()
        if upgraded != '2':
            # Old appointments keep their original price/duration, including their zones.
            for b in db.execute(text('SELECT id, service_id, therapist_id, date, start_minute, duration, status FROM bookings')).mappings().all():
                zones = db.execute(text('SELECT zones.id, zones.name FROM zones JOIN service_zones ON zone_id=zones.id WHERE service_id=:id'), {'id': b['service_id']}).mappings().all()
                db.execute(text('UPDATE bookings SET zones_json=:zones WHERE id=:id'), {'zones': json.dumps([dict(z) for z in zones], ensure_ascii=False), 'id': b['id']})
            # Rebuild the occupancy index at five-minute precision before serving requests.
            db.execute(text('DELETE FROM occupied_slots'))
            for b in db.execute(text("SELECT * FROM bookings WHERE status='confirmed'")).mappings().all():
                for minute in range(b['start_minute'], b['start_minute'] + b['duration'], 5):
                    db.execute(text('INSERT INTO occupied_slots (therapist_id,date,minute,booking_id) VALUES (:therapist,:date,:minute,:booking)'),
                               {'therapist': b['therapist_id'], 'date': b['date'], 'minute': minute, 'booking': b['id']})
            db.execute(text("INSERT OR REPLACE INTO salon_settings (key,value) VALUES ('schema_version','2')"))
