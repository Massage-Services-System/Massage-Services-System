import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from sqlalchemy import func, select
import pytest
from app.models import Booking, OccupiedSlot, Outbox, User, WorkSchedule
from app.security import ApiError
from app.seed import seed
from app.services import now_local


def test_seed_is_idempotent_and_zones_filter(application):
    before = application.salon.catalog()
    seed(application.Session)
    assert application.salon.catalog() == before
    assert len(before) == 6
    assert len(application.salon.therapists()) == 3
    assert all('neck' in x['zones'] for x in application.salon.catalog('neck'))
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(WorkSchedule)) == 18


@pytest.mark.parametrize('zone', ['', 'unknown'])
def test_unknown_zone_is_explicit(application, zone):
    with pytest.raises(ApiError) as error:
        application.salon.catalog(zone)
    assert error.value.status == 422


def test_booking_cancellation_releases_interval(application, user, day):
    before = application.salon.availability(1, 1, day)['slots']
    result = application.salon.book(user['id'], 1, 1, day, '10:00')
    assert result['price'] == 180 and result['duration'] == 60
    assert '10:00' not in application.salon.availability(1, 1, day)['slots']
    assert '10:30' not in application.salon.availability(1, 1, day)['slots']
    assert len(application.salon.visits(user['id'])) == 1
    application.salon.cancel(user['id'], result['id'])
    application.salon.cancel(user['id'], result['id'])  # idempotent cancellation
    assert application.salon.availability(1, 1, day)['slots'] == before


def test_different_duration_overlap_and_adjacent_booking(application, user, day):
    application.salon.book(user['id'], 3, 1, day, '10:00')  # 90 mins
    for time in ['10:00', '10:30', '11:00']:
        with pytest.raises(ApiError) as error:
            application.salon.book(user['id'], 5, 1, day, time)  # 30 mins
        assert error.value.status == 409
    assert application.salon.book(user['id'], 5, 1, day, '11:30')['status'] == 'confirmed'
    assert application.salon.book(user['id'], 1, 2, day, '10:00')['status'] == 'confirmed'


def test_concurrent_booking_is_atomic(application, user, day, monkeypatch):
    barrier = Barrier(2)
    original_slots = application.salon._slots
    def synchronized_slots(*args):
        result = original_slots(*args)
        barrier.wait(timeout=10)
        return result
    monkeypatch.setattr(application.salon, '_slots', synchronized_slots)
    def attempt(_):
        try:
            application.salon.book(user['id'], 3, 1, day, '10:00')
            return 201
        except ApiError as error:
            return error.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [201, 409]
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(Booking)) == 1
        assert db.scalar(select(func.count()).select_from(OccupiedSlot)) == 3


def test_user_cannot_view_or_cancel_other_users_booking(application, user, day):
    other = application.salon.upsert_user('demo:other', 'Other')
    booking = application.salon.book(user['id'], 1, 1, day, '10:00')
    assert application.salon.visits(other['id']) == []
    with pytest.raises(ApiError) as error:
        application.salon.cancel(other['id'], booking['id'])
    assert error.value.status == 404
    assert application.salon.visits(user['id'])[0]['status'] == 'confirmed'


@pytest.mark.parametrize('time', ['09:00', '18:00', '10:15', '10:00:01', '25:00', 'bad'])
def test_invalid_or_outside_work_time(application, user, day, time):
    with pytest.raises(ApiError) as error:
        application.salon.book(user['id'], 1, 1, day, time)
    assert error.value.status in (409, 422)


@pytest.mark.parametrize('date', ['2020-01-01', '2099-01-01', '2026-02-30', 'bad'])
def test_invalid_or_outside_booking_horizon(application, date):
    with pytest.raises(ApiError) as error:
        application.salon.availability(1, 1, date)
    assert error.value.status == 422


def test_sunday_has_no_slots(application):
    sunday = now_local().date() + dt.timedelta(days=1)
    while sunday.weekday() != 6:
        sunday += dt.timedelta(days=1)
    assert application.salon.availability(1, 1, sunday.isoformat())['slots'] == []


def test_no_slots_in_the_past_today(application):
    now = now_local()
    slots = application.salon.availability(1, 1, now.date().isoformat())['slots']
    assert all(int(s[:2]) * 60 + int(s[3:]) > now.hour * 60 + now.minute + 29 for s in slots)


def test_telegram_notifications_are_transactional(application, day):
    user = application.salon.upsert_user('123456789', 'Telegram User')
    booking = application.salon.book(user['id'], 1, 1, day, '10:00')
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 1
        item = db.scalar(select(Outbox))
        assert item.telegram_id == '123456789' and not item.sent
        assert booking['id'] in item.message
    application.salon.cancel(user['id'], booking['id'])
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 2

