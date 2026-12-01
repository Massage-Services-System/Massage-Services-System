import datetime as dt
import uuid
from zoneinfo import ZoneInfo
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from .models import Booking, OccupiedSlot, Outbox, Service, Therapist, User, WorkSchedule, Zone
from .security import ApiError

WARSAW = ZoneInfo('Europe/Warsaw')


def now_local():
    return dt.datetime.now(WARSAW)


def time_label(minute):
    return f'{minute // 60:02}:{minute % 60:02}'


def service_dict(service):
    return {k: getattr(service, k) for k in ('id', 'name', 'description', 'duration', 'price', 'category', 'icon')} | {'zones': [z.id for z in service.zones]}


def booking_dict(booking):
    date = dt.date.fromisoformat(booking.date)
    start = dt.datetime.combine(date, dt.time(booking.start_minute // 60, booking.start_minute % 60), WARSAW)
    end = start + dt.timedelta(minutes=booking.duration)
    return {'id': booking.id, 'date': booking.date, 'time': time_label(booking.start_minute), 'end_time': time_label(booking.start_minute + booking.duration),
        'duration': booking.duration, 'price': booking.price, 'status': booking.status,
        'past': end <= now_local(), 'started': start <= now_local(), 'service': booking.service.name,
        'service_id': booking.service_id, 'therapist': booking.therapist.name,
        'therapist_id': booking.therapist_id, 'note': booking.note}


class Salon:
    def __init__(self, Session):
        self.Session = Session

    def upsert_user(self, telegram_id, name, username=''):
        with self.Session.begin() as db:
            user = db.scalar(select(User).where(User.telegram_id == telegram_id))
            if not user:
                user = User(telegram_id=telegram_id, name=name, username=username)
                db.add(user)
            else:
                user.name, user.username = name, username
            try:
                db.flush()
            except IntegrityError:
                # A concurrent first login can win the unique telegram_id insert.
                db.rollback()
                with self.Session() as other:
                    existing = other.scalar(select(User).where(User.telegram_id == telegram_id))
                    return {'id': existing.id, 'name': existing.name, 'demo': existing.telegram_id.startswith('demo:')}
            return {'id': user.id, 'name': user.name, 'demo': user.telegram_id.startswith('demo:')}

    def user(self, user_id):
        with self.Session() as db:
            u = db.get(User, user_id)
            if not u:
                raise ApiError(401, 'unauthorized', 'Nie znaleziono użytkownika.')
            return {'id': u.id, 'name': u.name, 'demo': u.telegram_id.startswith('demo:')}

    def catalog(self, zone=None):
        with self.Session() as db:
            if zone is not None and (not zone or not db.get(Zone, zone)):
                raise ApiError(422, 'unknown_zone', 'Wybierz prawidłową strefę ciała.')
            query = select(Service).order_by(Service.id)
            if zone:
                query = query.where(Service.zones.any(Zone.id == zone))
            return [service_dict(s) for s in db.scalars(query)]

    def zones(self):
        with self.Session() as db:
            return [{'id': z.id, 'name': z.name} for z in db.scalars(select(Zone))]

    def therapists(self):
        with self.Session() as db:
            return [{k: getattr(t, k) for k in ('id', 'name', 'specialty', 'initials')} for t in db.scalars(select(Therapist).order_by(Therapist.id))]

    def parse_date(self, value):
        try:
            date = dt.date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ApiError(422, 'invalid_date', 'Podaj prawidłową datę.')
        if not now_local().date() <= date <= now_local().date() + dt.timedelta(days=60):
            raise ApiError(422, 'invalid_date', 'Wybierz datę w ciągu najbliższych 60 dni.')
        return date

    def _slots(self, db, service, therapist_id, date):
        if not db.get(Therapist, therapist_id):
            raise ApiError(404, 'therapist_not_found', 'Nie znaleziono masażysty.')
        work = db.scalar(select(WorkSchedule).where(WorkSchedule.therapist_id == therapist_id, WorkSchedule.weekday == date.weekday()))
        if not work:
            return []
        taken = set(db.scalars(select(OccupiedSlot.minute).where(OccupiedSlot.therapist_id == therapist_id, OccupiedSlot.date == date.isoformat())))
        now = now_local()
        return [minute for minute in range(work.start_minute, work.end_minute - service.duration + 1, 30)
            if dt.datetime.combine(date, dt.time(minute // 60, minute % 60), WARSAW) > now + dt.timedelta(minutes=30)
            and all(part not in taken for part in range(minute, minute + service.duration, 30))]

    def availability(self, service_id, therapist_id, date):
        day = self.parse_date(date)
        with self.Session() as db:
            service = db.get(Service, service_id)
            if not service:
                raise ApiError(404, 'service_not_found', 'Nie znaleziono masażu.')
            return {'date': date, 'timezone': 'Europe/Warsaw', 'slots': [time_label(m) for m in self._slots(db, service, therapist_id, day)]}

    def book(self, user_id, service_id, therapist_id, date, time, note=''):
        day = self.parse_date(date)
        try:
            parsed_time = dt.time.fromisoformat(time)
            minute = parsed_time.hour * 60 + parsed_time.minute
            if time != time_label(minute) or minute % 30:
                raise ValueError()
        except (ValueError, TypeError):
            raise ApiError(422, 'invalid_time', 'Wybierz pełny termin z listy.')
        if not isinstance(note, str) or len(note) > 500:
            raise ApiError(422, 'invalid_note', 'Notatka może mieć maksymalnie 500 znaków.')
        try:
            with self.Session.begin() as db:
                user, service = db.get(User, user_id), db.get(Service, service_id)
                if not user:
                    raise ApiError(401, 'unauthorized', 'Zaloguj się ponownie.')
                if not service:
                    raise ApiError(404, 'service_not_found', 'Nie znaleziono masażu.')
                if minute not in self._slots(db, service, therapist_id, day):
                    raise ApiError(409, 'slot_unavailable', 'Ten termin jest już niedostępny. Wybierz inną godzinę.')
                booking = Booking(id=uuid.uuid4().hex[:12].upper(), user_id=user_id, service_id=service_id, therapist_id=therapist_id,
                    date=date, start_minute=minute, duration=service.duration, price=service.price, status='confirmed', note=note,
                    created_at=dt.datetime.now(dt.timezone.utc).isoformat())
                db.add(booking)
                db.flush()
                for part in range(minute, minute + service.duration, 30):
                    db.add(OccupiedSlot(therapist_id=therapist_id, date=date, minute=part, booking_id=booking.id))
                result = booking_dict(booking)
                if not user.telegram_id.startswith('demo:'):
                    db.add(Outbox(telegram_id=user.telegram_id, message=f'🪷 Twoja wizyta jest potwierdzona\n\n{service.name}\n{date}, {time} (Warszawa)\n{booking.therapist.name}\n{service.duration} min · {service.price} zł\nNumer: {booking.id}\n\nSzczegóły i anulowanie w sekcji Moje wizyty.'))
                return result
        except IntegrityError:
            raise ApiError(409, 'slot_unavailable', 'Ktoś właśnie zarezerwował ten termin. Wybierz inną godzinę.')

    def visits(self, user_id):
        with self.Session() as db:
            return [booking_dict(b) for b in db.scalars(select(Booking).where(Booking.user_id == user_id).order_by(Booking.date.desc(), Booking.start_minute.desc()))]

    def cancel(self, user_id, booking_id):
        with self.Session.begin() as db:
            b = db.scalar(select(Booking).where(Booking.id == booking_id, Booking.user_id == user_id))
            if not b:
                raise ApiError(404, 'booking_not_found', 'Nie znaleziono tej wizyty.')
            details = booking_dict(b)
            if details['started'] and b.status != 'cancelled':
                raise ApiError(409, 'booking_started', 'Nie można anulować rozpoczętej wizyty.')
            if b.status != 'cancelled':
                b.status = 'cancelled'
                db.execute(delete(OccupiedSlot).where(OccupiedSlot.booking_id == b.id))
                user = db.get(User, user_id)
                if not user.telegram_id.startswith('demo:'):
                    db.add(Outbox(telegram_id=user.telegram_id, message=f'Anulowano wizytę {b.id}\n{b.service.name}\n{b.date}, {time_label(b.start_minute)}'))
            return booking_dict(b)

