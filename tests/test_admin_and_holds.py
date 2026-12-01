import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from sqlalchemy import func, select
import pytest
from app.api import Application
from app.models import Booking, BookingHold, OccupiedSlot
from app.security import ApiError, make_session
from conftest import json_body


@pytest.fixture
def admin(application):
    application.administration.setup_password_owner('admin', 'Test-owner-password-42!')
    result = application.auth_password({'login': 'admin', 'password': 'Test-owner-password-42!'}, 'test')
    return 'Bearer ' + result['access_token']


def test_admin_is_closed_to_guests_and_demo(application, user):
    for authorization, status in [('', 401), ('Bearer ' + make_session(user['id'], application.config.session_secret), 403)]:
        with pytest.raises(ApiError) as error:
            application.dispatch('GET', '/admin/zones', authorization=authorization)
        assert error.value.status == status


def test_console_registered_owner_can_manage_salon(application, admin):
    assert application.dispatch('GET', '/admin/me', authorization=admin)[0]['owner']
    with pytest.raises(ApiError):
        application.dispatch('POST', '/admin/login', {'login':'admin','password':'anything'})


def test_custom_duration_quote_and_forged_price_rejected(client, application):
    sid = application.salon.custom_service_id()
    response = client.post('/api/v1/quote',json={'service_id':sid,'zone_ids':['neck','left_thigh']})
    assert response.status_code == 200
    assert json_body(response)['duration'] == 30
    assert json_body(response)['price'] == 90
    assert client.post('/api/v1/quote',json={'service_id':sid,'zone_ids':['neck'],'duration':1,'price':0}).status_code == 422
    for zones in [[],['neck','neck'],['unknown']]:
        assert client.post('/api/v1/quote',json={'service_id':sid,'zone_ids':zones}).status_code == 422


def test_hold_blocks_whole_interval_and_release(application, user, day):
    sid = application.salon.custom_service_id()
    other = application.salon.upsert_user('demo:second','Other')
    hold = application.salon.hold(user['id'],sid,1,day,'10:00',['neck','left_thigh'])
    assert hold['expires_at'] > time.time()
    assert '10:00' not in application.salon.availability(sid,1,day,['neck'])['slots']
    assert '10:15' not in application.salon.availability(sid,1,day,['neck'])['slots']
    assert '10:30' in application.salon.availability(sid,1,day,['neck'])['slots']
    assert '10:00' in application.salon.availability(sid,2,day,['neck'])['slots']
    with pytest.raises(ApiError) as error:
        application.salon.hold(other['id'],sid,1,day,'10:15',['neck'])
    assert error.value.status == 409
    application.salon.release_hold(other['id'], hold['id'])  # cannot release another person's hold
    assert '10:00' not in application.salon.availability(sid,1,day,['neck'])['slots']
    application.salon.release_hold(user['id'],hold['id'])
    assert '10:00' in application.salon.availability(sid,1,day,['neck'])['slots']


def test_hold_race_uses_distinct_users_and_independent_connections(application, user, day):
    other = application.salon.upsert_user('demo:competing','Competitor')
    second = Application(application.config)
    barrier = Barrier(2)
    def attempt(pair):
        salon, uid = pair
        barrier.wait(timeout=5)
        try:
            return 201, salon.hold(uid,1,1,day,'10:00')['id']
        except ApiError as error:
            return error.status, None
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt,[(application.salon,user['id']),(second.salon,other['id'])]))
        assert sorted(status for status,_ in results) == [201,409]
        with application.Session() as db:
            assert db.scalar(select(func.count()).select_from(BookingHold)) == 1
    finally:
        second.engine.dispose()


def test_expired_hold_is_reusable_but_cannot_be_confirmed(application, user, day):
    hold = application.salon.hold(user['id'],1,1,day,'10:00')
    with application.Session.begin() as db:
        db.get(BookingHold,hold['id']).expires_at = int(time.time()) - 1
    with pytest.raises(ApiError) as error:
        application.salon.book(user['id'],1,1,day,'10:00',hold_id=hold['id'])
    assert error.value.code == 'hold_expired'
    assert '10:00' in application.salon.availability(1,1,day)['slots']


def test_active_hold_and_old_booking_keep_duration_price_and_zones(application, admin, user, day):
    sid = application.salon.custom_service_id()
    hold = application.salon.hold(user['id'],sid,1,day,'10:00',['neck','left_hand'])
    zone = next(z for z in application.salon.zones() if z['id'] == 'neck')
    application.salon.save_zone({k:v for k,v in (zone | {'duration_minutes':25}).items() if k != 'id'},'neck')
    assert application.salon.quote(sid,['neck','left_hand'])['duration'] == 30
    booking = application.salon.book(user['id'],sid,1,day,'10:00',zone_ids=['neck','left_hand'],hold_id=hold['id'])
    assert booking['duration'] == 15 and booking['price'] == 45
    assert booking['zones'][0]['duration_minutes'] == 10
    assert application.salon.visits(user['id'])[0] == booking
    assert '10:15' in application.salon.availability(sid,1,day,['left_hand'])['slots']
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(OccupiedSlot)) == 3


def test_admin_presets_survive_restart_and_schedule_conflict(application, admin, user, day):
    payload = {'name':'Testowy rytuał','description':'Plecy i kark','price':150,'category':'Relaks','icon':'lotus','zone_ids':['neck','upper_back'],'active':True}
    preset, status = application.dispatch('POST','/admin/presets',payload,authorization=admin)
    assert status == 201 and preset['duration'] == 30
    second = Application(application.config)
    try:
        assert any(p['id'] == preset['id'] and p['name'] == payload['name'] for p in second.salon.catalog())
    finally:
        second.engine.dispose()
    application.salon.book(user['id'],preset['id'],1,day,'10:00')
    import datetime as dt
    with pytest.raises(ApiError) as error:
        application.salon.save_schedule({'therapist_id':1,'weekday':dt.date.fromisoformat(day).weekday(),'start_minute':660,'end_minute':1080})
    assert error.value.code == 'schedule_conflict'
    application.salon.save_preset(payload | {'active':False},preset['id'])
    assert not any(p['id'] == preset['id'] for p in application.salon.catalog())
    assert application.salon.visits(user['id'])[0]['duration'] == 30
    application.salon.save_preset(payload | {'name':'Nowa nazwa'},preset['id'])
    assert application.salon.visits(user['id'])[0]['service'] == 'Testowy rytuał'


def test_http_hold_confirm_cancel_with_two_users(client, application, day):
    first = json_body(client.post('/api/v1/auth/demo',json={}))['access_token']
    second = json_body(client.post('/api/v1/auth/demo',json={}))['access_token']
    a, b = {'Authorization':'Bearer ' + first}, {'Authorization':'Bearer ' + second}
    sid = application.salon.custom_service_id()
    selection = {'service_id':sid,'therapist_id':1,'date':day,'time':'10:00','zone_ids':['neck','left_thigh']}
    hold_response = client.post('/api/v1/holds',json=selection,headers=a)
    assert hold_response.status_code == 201
    hold = json_body(hold_response)
    assert client.post('/api/v1/holds',json=selection,headers=b).status_code == 409
    assert client.post('/api/v1/bookings',json=selection | {'hold_id':hold['id']},headers=b).status_code == 409
    booking = client.post('/api/v1/bookings',json=selection | {'hold_id':hold['id']},headers=a)
    assert booking.status_code == 201
    assert json_body(booking)['duration'] == 30 and json_body(booking)['price'] == 90
    assert client.post('/api/v1/bookings',json=selection,headers=b).status_code == 409
    assert client.post('/api/v1/bookings',json=selection | {'price':0},headers=b).status_code == 422
    result = json_body(booking)
    assert client.post(f"/api/v1/bookings/{result['id']}/cancel",json={},headers=a).status_code == 200
    slots = client.get(f'/api/v1/availability?service_id={sid}&therapist_id=1&date={day}&zone_ids=neck,left_thigh')
    assert '10:00' in json_body(slots)['slots']


def test_hold_competes_with_direct_booking(application, user, day):
    other = application.salon.upsert_user('demo:direct','Direct booking')
    barrier = Barrier(2)
    def attempt(kind):
        barrier.wait(timeout=5)
        try:
            if kind == 'hold':
                application.salon.hold(user['id'],1,1,day,'10:00')
            else:
                application.salon.book(other['id'],1,1,day,'10:00')
            return 201
        except ApiError as error:
            return error.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt,['hold','book'])) == [201,409]


def test_replacing_hold_releases_previous_interval(application, user, day):
    first = application.salon.hold(user['id'],1,1,day,'10:00')
    second = application.salon.hold(user['id'],1,1,day,'12:00')
    assert first['id'] != second['id']
    application.salon.release_hold(user['id'],first['id'])
    slots = application.salon.availability(1,1,day)['slots']
    assert '10:00' in slots and '12:00' not in slots


def test_admin_http_validation_and_authorization(client, admin):
    assert client.get('/admin').status_code == 200
    assert client.get('/api/v1/admin/zones').status_code == 401
    headers = {'Authorization':admin}
    assert client.get('/api/v1/admin/zones',headers=headers).status_code == 200
    for minutes in [0,7,125,'10']:
        assert client.post('/api/v1/admin/zones/neck',json={'name':'Kark','duration_minutes':minutes},headers=headers).status_code == 422
    assert client.post('/api/v1/admin/zones/neck',json={'name':'  ','duration_minutes':10},headers=headers).status_code == 422


def test_existing_database_upgrade_preserves_appointments(application, user, day, tmp_path):
    before = application.salon.book(user['id'],1,1,day,'10:00')
    path = application.engine.url.database
    application.engine.dispose()
    # Recreate the previous column layout, then let the real startup migration run.
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE bookings DROP COLUMN zones_json')
        for column in ['duration_minutes','active','sort_order']:
            db.execute(f'ALTER TABLE zones DROP COLUMN {column}')
        for column in ['active','is_custom']:
            db.execute(f'ALTER TABLE services DROP COLUMN {column}')
        db.execute('DELETE FROM salon_settings')
        db.execute('DELETE FROM occupied_slots WHERE minute % 30 != 0')
    upgraded = Application(application.config)
    try:
        result = upgraded.salon.visits(user['id'])[0]
        assert (result['id'],result['duration'],result['price']) == (before['id'],60,180)
        assert '10:15' not in upgraded.salon.availability(1,1,day)['slots']
        with upgraded.Session() as db:
            assert db.scalar(select(func.count()).select_from(OccupiedSlot)) == 12
        from pathlib import Path
        assert list(Path(path).parent.glob('test.db.before-admin-*.bak'))
    finally:
        upgraded.engine.dispose()
