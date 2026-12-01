import datetime as dt
import json
import time as clock
import uuid
from contextlib import contextmanager
from zoneinfo import ZoneInfo
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError
from .models import Booking, BookingHold, OccupiedSlot, Outbox, SalonSettings, Service, Therapist, TherapistDayOff, User, WorkSchedule, Zone
from .security import ApiError

WARSAW = ZoneInfo('Europe/Warsaw')


def now_local():
    return dt.datetime.now(WARSAW)


def time_label(minute):
    return f'{minute // 60:02}:{minute % 60:02}'


def zone_dict(zone):
    return {key: getattr(zone, key) for key in ('id', 'name', 'duration_minutes', 'active', 'sort_order')}


def service_dict(service):
    result = {key: getattr(service, key) for key in ('id', 'name', 'description', 'price', 'category', 'icon', 'active')}
    return result | {'duration': sum(z.duration_minutes for z in service.zones), 'zones': [z.id for z in service.zones],
                     'available': service.active and bool(service.zones) and all(z.active for z in service.zones) and sum(z.duration_minutes for z in service.zones) <= 480}


def booking_dict(booking):
    start = dt.datetime.combine(dt.date.fromisoformat(booking.date), dt.time(booking.start_minute // 60, booking.start_minute % 60), WARSAW)
    return {'id': booking.id, 'date': booking.date, 'time': time_label(booking.start_minute), 'end_time': time_label(booking.start_minute + booking.duration),
            'duration': booking.duration, 'price': booking.price, 'status': booking.status, 'past': start + dt.timedelta(minutes=booking.duration) <= now_local(),
            'started': start <= now_local(), 'service': booking.service_name or booking.service.name, 'service_id': booking.service_id,
            'therapist': booking.therapist.name, 'therapist_id': booking.therapist_id, 'note': booking.note, 'zones': json.loads(booking.zones_json)}


class Salon:
    def __init__(self, Session):
        self.Session = Session

    @contextmanager
    def write(self):
        # Acquire the SQLite write lock BEFORE checking availability. This serializes
        # hold/confirm/cancel across processes, not just threads in this Python worker.
        with self.Session() as db:
            try:
                if db.bind.dialect.name == 'sqlite':
                    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    def policy(self, db=None):
        if db is not None:
            return json.loads(db.get(SalonSettings, 'policy').value)
        with self.Session() as session:
            return self.policy(session)

    def upsert_user(self, telegram_id, name, username=''):
        with self.write() as db:
            user = db.scalar(select(User).where(User.telegram_id == telegram_id))
            if not user:
                user = User(telegram_id=telegram_id, name=name, username=username)
                db.add(user)
            else:
                user.name, user.username = name, username
            db.flush()
            return {'id': user.id, 'name': user.name, 'demo': user.telegram_id.startswith('demo:')}

    def user(self, user_id):
        with self.Session() as db:
            user = db.get(User, user_id)
            if not user:
                raise ApiError(401, 'unauthorized', 'Zaloguj się ponownie.')
            return {'id': user.id, 'name': user.name, 'demo': user.telegram_id.startswith('demo:')}

    def catalog(self, zone=None, admin=False):
        with self.Session() as db:
            if zone is not None and (not zone or not (item := db.get(Zone, zone)) or not item.active):
                raise ApiError(422, 'unknown_zone', 'Wybierz prawidłową strefę ciała.')
            query = select(Service).where(Service.is_custom.is_(False)).order_by(Service.id)
            if not admin:
                query = query.where(Service.active.is_(True))
            if zone:
                query = query.where(Service.zones.any(Zone.id == zone))
            result = [service_dict(s) for s in db.scalars(query)]
            return result if admin else [s for s in result if s['available']]

    def zones(self, admin=False):
        with self.Session() as db:
            query = select(Zone).order_by(Zone.sort_order, Zone.id)
            if not admin:
                query = query.where(Zone.active.is_(True))
            return [zone_dict(z) for z in db.scalars(query)]

    def therapists(self, admin=False):
        with self.Session() as db:
            query = select(Therapist).order_by(Therapist.id)
            if not admin:
                query = query.where(Therapist.active.is_(True))
            return [{k: getattr(t, k) for k in ('id', 'name', 'specialty', 'initials', 'photo_url', 'active')} for t in db.scalars(query)]

    def custom_service_id(self):
        with self.Session() as db:
            return db.scalar(select(Service.id).where(Service.is_custom.is_(True)))

    def _quote(self, db, service_id, zone_ids=None):
        service = db.get(Service, service_id)
        if not service or not service.active:
            raise ApiError(404, 'service_not_found', 'Ten masaż jest niedostępny.')
        ids = zone_ids if zone_ids is not None else [z.id for z in service.zones]
        if not ids or len(ids) != len(set(ids)) or len(ids) > 40:
            raise ApiError(422, 'invalid_zones', 'Wybierz co najmniej jedną strefę, bez powtórzeń.')
        zones = [db.get(Zone, key) for key in ids]
        if any(not z or not z.active for z in zones):
            raise ApiError(422, 'invalid_zones', 'Jedna z wybranych stref jest już niedostępna. Odśwież wybór.')
        if not service.is_custom and set(ids) != {z.id for z in service.zones}:
            raise ApiError(422, 'preset_zones', 'Do własnego zestawu stref wybierz Twój masaż.')
        duration = sum(z.duration_minutes for z in zones)
        if duration > 480:
            raise ApiError(422, 'session_too_long', 'Sesja może trwać maksymalnie 480 minut.')
        return {'service_id': service.id, 'name': service.name, 'duration': duration,
                'price': duration * self.policy(db)['price_per_minute'] if service.is_custom else service.price,
                'zones': [zone_dict(z) for z in zones]}

    def quote(self, service_id, zone_ids=None):
        with self.Session() as db:
            return self._quote(db, service_id, zone_ids)

    def parse_date(self, value):
        try:
            date = dt.date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ApiError(422, 'invalid_date', 'Podaj prawidłową datę.')
        if not now_local().date() <= date <= now_local().date() + dt.timedelta(days=self.policy()['horizon_days']):
            raise ApiError(422, 'invalid_date', 'Wybierz datę w dostępnym okresie rezerwacji.')
        return date

    def _slots(self, db, duration, therapist_id, date, user_id=None):
        therapist = db.get(Therapist, therapist_id)
        if not therapist or not therapist.active:
            raise ApiError(404, 'therapist_not_found', 'Nie znaleziono masażysty.')
        work = db.scalar(select(WorkSchedule).where(WorkSchedule.therapist_id == therapist_id, WorkSchedule.weekday == date.weekday()))
        if not work or not work.enabled or db.get(TherapistDayOff, (therapist_id, date.isoformat())):
            return []
        intervals = [(b.start_minute, b.start_minute + b.duration) for b in db.scalars(select(Booking).where(
            Booking.therapist_id == therapist_id, Booking.date == date.isoformat(), Booking.status == 'confirmed'))]
        holds = select(BookingHold).where(BookingHold.therapist_id == therapist_id, BookingHold.date == date.isoformat(), BookingHold.expires_at > int(clock.time()))
        if user_id is not None:
            holds = holds.where(BookingHold.user_id != user_id)
        intervals += [(h.start_minute, h.start_minute + h.duration) for h in db.scalars(holds)]
        policy = self.policy(db)
        earliest = now_local() + dt.timedelta(minutes=policy['lead_minutes'])
        return [minute for minute in range(work.start_minute, work.end_minute - duration + 1, policy['slot_step'])
                if dt.datetime.combine(date, dt.time(minute // 60, minute % 60), WARSAW) > earliest
                and not any(minute < end and minute + duration > start for start, end in intervals)]

    def availability(self, service_id, therapist_id, date, zone_ids=None, user_id=None):
        day = self.parse_date(date)
        with self.Session() as db:
            quote = self._quote(db, service_id, zone_ids)
            return {'date': date, 'timezone': 'Europe/Warsaw', 'duration': quote['duration'], 'price': quote['price'],
                    'slots': [time_label(m) for m in self._slots(db, quote['duration'], therapist_id, day, user_id)]}

    def _minute(self, value):
        try:
            parsed = dt.time.fromisoformat(value)
            minute = parsed.hour * 60 + parsed.minute
            if value != time_label(minute) or minute % 5:
                raise ValueError()
            return minute
        except (TypeError, ValueError):
            raise ApiError(422, 'invalid_time', 'Wybierz godzinę z listy.')

    def hold(self, user_id, service_id, therapist_id, date, time, zone_ids=None):
        day, minute = self.parse_date(date), self._minute(time)
        with self.write() as db:
            db.execute(delete(BookingHold).where(BookingHold.expires_at <= int(clock.time())))
            quote = self._quote(db, service_id, zone_ids)
            if not db.get(User, user_id):
                raise ApiError(401, 'unauthorized', 'Zaloguj się ponownie.')
            if minute not in self._slots(db, quote['duration'], therapist_id, day, user_id):
                raise ApiError(409, 'slot_unavailable', 'Ktoś właśnie wybrał ten termin. Wybierz inną godzinę.')
            db.execute(delete(BookingHold).where(BookingHold.user_id == user_id))
            hold = BookingHold(id=uuid.uuid4().hex, user_id=user_id, service_id=service_id, therapist_id=therapist_id, date=date,
                               start_minute=minute, duration=quote['duration'], price=quote['price'], zones_json=json.dumps(quote['zones'], ensure_ascii=False),
                               expires_at=int(clock.time()) + self.policy(db)['hold_minutes'] * 60)
            db.add(hold)
            return {'id': hold.id, 'expires_at': hold.expires_at, 'quote': quote}

    def release_hold(self, user_id, hold_id):
        with self.write() as db:
            db.execute(delete(BookingHold).where(BookingHold.id == hold_id, BookingHold.user_id == user_id))
        return {'released': True}

    def book(self, user_id, service_id, therapist_id, date, time, note='', zone_ids=None, hold_id=None):
        day, minute = self.parse_date(date), self._minute(time)
        if not isinstance(note, str) or len(note) > 500:
            raise ApiError(422, 'invalid_note', 'Notatka może mieć maksymalnie 500 znaków.')
        try:
            with self.write() as db:
                user, service = db.get(User, user_id), db.get(Service, service_id)
                if not user:
                    raise ApiError(401, 'unauthorized', 'Zaloguj się ponownie.')
                if not service:
                    raise ApiError(404, 'service_not_found', 'Nie znaleziono masażu.')
                if hold_id:
                    hold = db.get(BookingHold, hold_id)
                    if not hold or hold.user_id != user_id or hold.expires_at <= int(clock.time()):
                        raise ApiError(409, 'hold_expired', 'Czas na potwierdzenie minął. Wybierz termin ponownie.')
                    zones = json.loads(hold.zones_json)
                    if (hold.service_id, hold.therapist_id, hold.date, hold.start_minute) != (service_id, therapist_id, date, minute) or (zone_ids is not None and sorted(zone_ids) != sorted(z['id'] for z in zones)):
                        raise ApiError(409, 'hold_changed', 'Wybór zmienił się. Zarezerwuj termin ponownie.')
                    quote = {'duration': hold.duration, 'price': hold.price, 'zones': zones}
                else:
                    quote = self._quote(db, service_id, zone_ids)
                if minute not in self._slots(db, quote['duration'], therapist_id, day, user_id):
                    raise ApiError(409, 'slot_unavailable', 'Ten termin jest już niedostępny. Wybierz inną godzinę.')
                booking = Booking(id=uuid.uuid4().hex[:12].upper(), user_id=user_id, service_id=service_id, therapist_id=therapist_id,
                                  date=date, start_minute=minute, duration=quote['duration'], price=quote['price'], status='confirmed', note=note,
                                  created_at=dt.datetime.now(dt.timezone.utc).isoformat(), zones_json=json.dumps(quote['zones'], ensure_ascii=False), service_name=service.name)
                db.add(booking)
                db.flush()
                for part in range(minute, minute + booking.duration, 5):
                    db.add(OccupiedSlot(therapist_id=therapist_id, date=date, minute=part, booking_id=booking.id))
                db.execute(delete(BookingHold).where(BookingHold.user_id == user_id))
                result = booking_dict(booking)
                if not user.telegram_id.startswith('demo:'):
                    db.add(Outbox(telegram_id=user.telegram_id, message=f"Twoja wizyta jest potwierdzona\n{service.name}\n{date}, {time} (Warszawa)\n{booking.therapist.name}\n{booking.duration} min · {booking.price} zł\nNumer: {booking.id}"))
                return result
        except IntegrityError:
            raise ApiError(409, 'slot_unavailable', 'Ktoś właśnie zarezerwował ten termin. Wybierz inną godzinę.')
        except OperationalError as error:
            if 'locked' in str(error).lower():
                raise ApiError(409, 'slot_unavailable', 'Termin jest sprawdzany. Odśwież dostępność.')
            raise

    def visits(self, user_id=None, date=None, offset=0, limit=1000):
        with self.Session() as db:
            query = select(Booking).order_by(Booking.date.desc(), Booking.start_minute.desc())
            if user_id is not None:
                query = query.where(Booking.user_id == user_id)
            if date:
                query = query.where(Booking.date == date)
            result = []
            for b in db.scalars(query.offset(offset).limit(limit)):
                item = booking_dict(b)
                if user_id is None:
                    user = db.get(User, b.user_id)
                    item['customer'] = user.name
                    item['contact_available'] = user.telegram_id.isdecimal()
                result.append(item)
            return result

    def cancel(self, user_id, booking_id, admin=False):
        with self.write() as db:
            query = select(Booking).where(Booking.id == booking_id)
            if not admin:
                query = query.where(Booking.user_id == user_id)
            b = db.scalar(query)
            if not b:
                raise ApiError(404, 'booking_not_found', 'Nie znaleziono tej wizyty.')
            if booking_dict(b)['started'] and b.status != 'cancelled':
                raise ApiError(409, 'booking_started', 'Nie można anulować rozpoczętej wizyty.')
            if b.status != 'cancelled':
                b.status = 'cancelled'
                db.execute(delete(OccupiedSlot).where(OccupiedSlot.booking_id == b.id))
                user = db.get(User, b.user_id)
                if not user.telegram_id.startswith('demo:'):
                    db.add(Outbox(telegram_id=user.telegram_id, message=f'Anulowano wizytę {b.id}\n{b.service.name}\n{b.date}, {time_label(b.start_minute)}'))
            return booking_dict(b)

    def save_zone(self, data, zone_id=None):
        with self.write() as db:
            if zone_id:
                zone = db.get(Zone, zone_id)
                if not zone:
                    raise ApiError(404, 'not_found', 'Nie znaleziono strefy.')
            else:
                if db.get(Zone, data['id']):
                    raise ApiError(409, 'duplicate_zone', 'Ta strefa już istnieje.')
                zone = Zone(id=data['id'])
                db.add(zone)
            for key, value in data.items():
                setattr(zone, key, value.strip() if isinstance(value, str) else value)
            db.flush()
            return zone_dict(zone)

    def save_preset(self, data, service_id=None):
        with self.write() as db:
            if len(set(data['zone_ids'])) != len(data['zone_ids']):
                raise ApiError(422, 'invalid_zones', 'Strefy nie mogą się powtarzać.')
            zones = [db.get(Zone, key) for key in data['zone_ids']]
            if any(not z or not z.active for z in zones) or sum(z.duration_minutes for z in zones) > 480:
                raise ApiError(422, 'invalid_zones', 'Wybierz aktywne strefy; maksymalnie 480 minut.')
            s = db.get(Service, service_id) if service_id else Service(is_custom=False)
            if s is None or s.is_custom:
                raise ApiError(404, 'not_found', 'Nie znaleziono presetu.')
            for key, value in data.items():
                if key != 'zone_ids':
                    setattr(s, key, value.strip() if isinstance(value, str) else value)
            s.zones, s.duration = zones, sum(z.duration_minutes for z in zones)
            db.add(s)
            db.flush()
            return service_dict(s)

    def save_policy(self, data):
        with self.write() as db:
            db.get(SalonSettings, 'policy').value = json.dumps(data)
        return data

    def schedules(self):
        with self.Session() as db:
            return [{key: getattr(s, key) for key in ('therapist_id', 'weekday', 'start_minute', 'end_minute', 'enabled')} for s in db.scalars(select(WorkSchedule).order_by(WorkSchedule.therapist_id, WorkSchedule.weekday))]

    def save_schedule(self, data):
        if data['start_minute'] >= data['end_minute']:
            raise ApiError(422, 'invalid_schedule', 'Koniec pracy musi być później niż początek.')
        with self.write() as db:
            if not db.get(Therapist, data['therapist_id']):
                raise ApiError(404, 'not_found', 'Nie znaleziono masażysty.')
            for b in db.scalars(select(Booking).where(Booking.therapist_id == data['therapist_id'], Booking.status == 'confirmed', Booking.date >= now_local().date().isoformat())):
                if dt.date.fromisoformat(b.date).weekday() == data['weekday'] and (not data.get('enabled', True) or b.start_minute < data['start_minute'] or b.start_minute + b.duration > data['end_minute']):
                    raise ApiError(409, 'schedule_conflict', 'Nowe godziny kolidują z potwierdzoną wizytą.')
            row = db.scalar(select(WorkSchedule).where(WorkSchedule.therapist_id == data['therapist_id'], WorkSchedule.weekday == data['weekday']))
            if not row:
                row = WorkSchedule(**data)
                db.add(row)
            else:
                row.start_minute, row.end_minute = data['start_minute'], data['end_minute']
                row.enabled = data.get('enabled', True)
        return data

    def save_therapist(self, data, therapist_id=None):
        with self.write() as db:
            therapist = db.get(Therapist, therapist_id) if therapist_id else Therapist()
            if therapist is None:
                raise ApiError(404, 'not_found', 'Nie znaleziono masazysty.')
            if therapist_id and not data['active']:
                conflict = db.scalar(select(Booking.id).where(Booking.therapist_id == therapist_id,
                    Booking.status == 'confirmed', Booking.date >= now_local().date().isoformat()).limit(1))
                if conflict:
                    raise ApiError(409, 'schedule_conflict', 'Masazysta ma przyszle wizyty. Najpierw je anuluj.')
            for key, value in data.items():
                setattr(therapist, key, value)
            db.add(therapist)
            db.flush()
            return {k: getattr(therapist, k) for k in ('id', 'name', 'specialty', 'initials', 'photo_url', 'active')}

    def days_off(self):
        with self.Session() as db:
            return [{'therapist_id': r.therapist_id, 'date': r.date} for r in db.scalars(
                select(TherapistDayOff).where(TherapistDayOff.date >= now_local().date().isoformat()).order_by(TherapistDayOff.date).limit(1000))]

    def save_day_off(self, data):
        self.parse_date(data['date'])
        with self.write() as db:
            if not db.get(Therapist, data['therapist_id']):
                raise ApiError(404, 'not_found', 'Nie znaleziono masazysty.')
            key = data['therapist_id'], data['date']
            existing = db.get(TherapistDayOff, key)
            if data['off']:
                if db.scalar(select(Booking.id).where(Booking.therapist_id == key[0], Booking.date == key[1], Booking.status == 'confirmed').limit(1)):
                    raise ApiError(409, 'schedule_conflict', 'Ten dzien ma potwierdzone wizyty. Najpierw je anuluj.')
                if not existing:
                    db.add(TherapistDayOff(therapist_id=key[0], date=key[1]))
                db.execute(delete(BookingHold).where(BookingHold.therapist_id == key[0], BookingHold.date == key[1]))
            elif existing:
                db.delete(existing)
        return data
