import base64
import io
import re
import time
from pathlib import Path
from PIL import Image
import pytest
from sqlalchemy import select
from app.models import AdminAccess, AdminAudit, Outbox, OwnerCredential, SalonOwner
from app.security import ApiError, credential_version, make_session
from conftest import json_body


@pytest.fixture
def owner(application):
    user = application.salon.upsert_user('987654321', 'Owner')
    # Simulate an existing owner database being upgraded through the console.
    with application.Session.begin() as db:
        db.add(SalonOwner(user_id=user['id'], created_at='2026-01-01T00:00:00+00:00'))
    application.administration.setup_password_owner('admin', 'Test-owner-password-42!')
    result = application.auth_password({'login': 'admin', 'password': 'Test-owner-password-42!'}, 'test')
    return {'Authorization':'Bearer ' + result['access_token']}


def auth(application, telegram_id, name='Customer'):
    user = application.salon.upsert_user(telegram_id,name)
    return user, {'Authorization':'Bearer ' + make_session(user['id'], application.config.session_secret)}


def test_registration_cannot_self_promote_and_revocation_is_immediate(client, application, owner):
    user, headers = auth(application,'123456789','Staff')
    assert client.post('/api/v1/admin/access/request',json={},headers=headers).status_code == 200
    assert json_body(client.get('/api/v1/admin/access',headers=headers))['status'] == 'pending'
    assert client.get('/api/v1/admin/bookings',headers=headers).status_code == 403
    assert client.post(f"/api/v1/admin/access/requests/{user['id']}",json={'status':'approved'},headers=headers).status_code == 403
    assert client.post(f"/api/v1/admin/access/requests/{user['id']}",json={'status':'approved'},headers=owner).status_code == 200
    assert client.get('/api/v1/admin/bookings',headers=headers).status_code == 200
    assert client.get('/api/v1/admin/access/requests',headers=headers).status_code == 403
    assert client.post(f"/api/v1/admin/access/requests/{user['id']}",json={'status':'rejected'},headers=owner).status_code == 200
    assert client.get('/api/v1/admin/bookings',headers=headers).status_code == 403


def test_demo_cannot_register_for_admin(client, application):
    user, headers = auth(application,'demo:untrusted')
    assert client.post('/api/v1/admin/access/request',json={},headers=headers).status_code == 403
    with application.Session() as db:
        assert db.get(AdminAccess,user['id']) is None


def test_admin_access_expires_after_one_hour(client, application, owner):
    user = application.salon.upsert_user('987654321','Owner')
    with application.Session() as db:
        version = credential_version(db.get(OwnerCredential, user['id']).password_hash)
    token = make_session(user['id'],application.config.session_secret,now=int(time.time()) - 3601,version=version)
    headers = {'Authorization':'Bearer ' + token}
    assert client.get('/api/v1/me',headers=headers).status_code == 200
    assert client.get('/api/v1/admin/bookings',headers=headers).status_code == 401


def test_independent_staff_hours_days_off_and_protected_appointments(client, application, owner, day):
    import datetime as dt
    weekday = dt.date.fromisoformat(day).weekday()
    schedule = {'therapist_id':2,'weekday':weekday,'start_minute':720,'end_minute':960,'enabled':True}
    assert client.post('/api/v1/admin/schedules',json=schedule,headers=owner).status_code == 200
    assert '10:00' in application.salon.availability(1,1,day)['slots']
    assert '10:00' not in application.salon.availability(1,2,day)['slots']
    assert '12:00' in application.salon.availability(1,2,day)['slots']
    assert client.post('/api/v1/admin/days-off',json={'therapist_id':2,'date':day},headers=owner).status_code == 200
    assert application.salon.availability(1,2,day)['slots'] == []
    assert client.post('/api/v1/admin/days-off',json={'therapist_id':2,'date':day,'off':False},headers=owner).status_code == 200
    user, _ = auth(application,'123456789')
    application.salon.book(user['id'],1,2,day,'12:00')
    assert client.post('/api/v1/admin/days-off',json={'therapist_id':2,'date':day},headers=owner).status_code == 409
    assert client.post('/api/v1/admin/schedules',json=schedule | {'enabled':False},headers=owner).status_code == 409


def test_disabled_weekday_survives_restart(application, day):
    import datetime as dt
    from app.api import Application
    application.salon.save_schedule({'therapist_id':1,'weekday':dt.date.fromisoformat(day).weekday(),'start_minute':600,'end_minute':1080,'enabled':False})
    second = Application(application.config)
    try:
        assert second.salon.availability(1,1,day)['slots'] == []
    finally:
        second.engine.dispose()


def test_new_staff_photo_is_reencoded_and_metadata_removed(client, application, owner, tmp_path, monkeypatch):
    import app.administration as admin
    monkeypatch.setattr(admin,'ROOT',tmp_path)
    profile = {'name':'Test Therapist','specialty':'Relaxation','initials':'TT','active':True}
    created = client.post('/api/v1/admin/therapists',json=profile,headers=owner)
    assert created.status_code == 201
    tid = json_body(created)['id']
    image = Image.new('RGB',(800,600),'#b6975c')
    buffer = io.BytesIO()
    image.save(buffer,'JPEG',exif=b'Exif\x00\x00private-metadata')
    uploaded = client.post(f'/api/v1/admin/therapists/{tid}/photo',json={'image':base64.b64encode(buffer.getvalue()).decode()},headers=owner)
    assert uploaded.status_code == 200
    photo_url = json_body(uploaded)['photo_url']
    assert re.fullmatch(r'/photos/[a-f0-9]{32}\.webp',photo_url)
    photo = tmp_path / 'data/public/photos' / photo_url.split('/')[-1]
    with Image.open(photo) as result:
        assert result.size == (512,512) and result.format == 'WEBP'
        assert not result.getexif()
    assert b'private-metadata' not in photo.read_bytes()
    for data in ['invalid base64',base64.b64encode(b'<svg onload="alert(1)"></svg>').decode()]:
        assert client.post(f'/api/v1/admin/therapists/{tid}/photo',json={'image':data},headers=owner).status_code == 422


def test_contact_only_targets_booking_owner_and_never_exposes_ids(client, application, owner, day):
    customer, headers = auth(application,'123456789')
    other, other_headers = auth(application,'222222222','Other')
    booking = application.salon.book(customer['id'],1,1,day,'10:00')
    response = client.post(f"/api/v1/admin/bookings/{booking['id']}/message",json={'message':'Your appointment is confirmed.'},headers=owner)
    assert response.status_code == 202
    assert client.post(f"/api/v1/admin/bookings/{booking['id']}/message",json={'message':'Unauthorised'},headers=other_headers).status_code == 403
    with application.Session() as db:
        messages = list(db.scalars(select(Outbox).where(Outbox.message.contains('Your appointment'))))
        assert len(messages) == 1 and messages[0].telegram_id == '123456789'
        audits = list(db.scalars(select(AdminAudit)))
        assert not any('Your appointment' in a.action for a in audits)
    with pytest.raises(ApiError) as error:
        application.administration.customer_message(other['id'],booking['id'],'Cannot impersonate')
    assert error.value.status == 404
    application.administration.customer_message(customer['id'],booking['id'],'Thank you')
    for path in ['/api/v1/zones','/api/v1/massages','/api/v1/therapists','/api/v1/config']:
        body = client.get(path).text
        assert all(secret not in body for secret in ['123456789','987654321','Thank you',application.config.session_secret,application.config.bot_token])
    assert client.get('/api/v1/admin/bookings',headers=headers).status_code == 403


def test_message_rate_limit(application, owner, day):
    customer, _ = auth(application,'123456789')
    booking = application.salon.book(customer['id'],1,1,day,'10:00')
    for _ in range(5):
        application.administration.customer_message(customer['id'],booking['id'],'Hello')
    with pytest.raises(ApiError) as error:
        application.administration.customer_message(customer['id'],booking['id'],'Too many')
    assert error.value.status == 429


def test_failed_notification_does_not_block_other_customers(application):
    from app.bot import flush_outbox
    class FakeTelegram:
        def __init__(self):
            self.received = []
        def call(self, method, **payload):
            if payload['chat_id'] == 'blocked':
                raise RuntimeError('Blocked')
            self.received.append(payload['chat_id'])
    with application.Session.begin() as db:
        db.add_all([Outbox(telegram_id='blocked',message='First'),Outbox(telegram_id='222',message='Second')])
    bot = FakeTelegram()
    flush_outbox(bot,application)
    assert bot.received == ['222']
    with application.Session() as db:
        pending = db.scalar(select(Outbox).where(Outbox.telegram_id == 'blocked'))
        assert not pending.sent and pending.attempts == 1 and pending.retry_after > time.time()


def test_assets_are_cached_and_private_data_never_is(client):
    root = Path(__file__).resolve().parents[1]
    html = (root / 'frontend/index.html').read_text(encoding='utf-8')
    assets = re.findall(r'(?:href|src)="(/assets/[^"?]+)"',html)
    for asset in assets:
        response = client.get(asset)
        assert response.status_code == 200,asset
        if re.search(r'\.[a-f0-9]{12}\.',asset):
            assert response.headers['cache-control'] == 'public, max-age=31536000, immutable'
    assert client.get('/assets/runtime-config.js').headers['cache-control'] == 'no-store'
    assert client.get('/api/v1/admin/bookings').headers['cache-control'] == 'no-store'
    assert client.get('/api/v1/bookings').headers['cache-control'] == 'no-store'
    assert 'object-src' in client.get('/').headers['content-security-policy']
    assert client.post('/api/v1/auth/telegram',content=b'x'*32769,headers={'Content-Type':'application/json'}).status_code == 413
    for path in ['/.env','/data/massage.db','/app/config.py','/photos/../massage.db']:
        assert client.get(path).status_code == 404


def test_footer_contrast_and_accessible_brand_name():
    root = Path(__file__).resolve().parents[1]
    html = (root / 'frontend/index.html').read_text(encoding='utf-8')
    assert 'aria-label="MASSAGE SERVICES SYSTEM' in html
    def luminance(rgb):
        values = [int(rgb[i:i+2],16)/255 for i in (0,2,4)]
        linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in values]
        return sum(a*b for a,b in zip(linear,[.2126,.7152,.0722]))
    assert (luminance('8a9485')+.05)/(luminance('0c0d0b')+.05) >= 4.5


def test_public_proxy_cannot_enable_local_demo(client):
    for headers in [{'Host':'public.example'},{'X-Forwarded-For':'203.0.113.1'},{'CF-Connecting-IP':'203.0.113.1'}]:
        assert client.post('/api/v1/auth/demo',json={},headers=headers).status_code == 403
        assert not json_body(client.get('/api/v1/config',headers=headers))['demo_available']
