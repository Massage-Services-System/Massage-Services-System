import time
from sqlalchemy import func, select
import pytest
from app.api import Application
from app.models import AdminAccess, AdminAudit, AdminLoginAttempt, Outbox, OwnerCredential, SalonOwner, User
from app.security import ApiError, credential_version, hash_password, make_session, verify_password
from conftest import json_body

PASSWORD = 'Test-owner-password-42!'


def sign_in(client, login='admin', password=PASSWORD):
    return client.post('/api/v1/admin/login', json={'login': login, 'password': password})


def test_password_owner_needs_no_telegram_and_survives_restart(application, client):
    owner = application.administration.setup_password_owner('Admin', PASSWORD)
    with application.Session() as db:
        credential = db.get(OwnerCredential, owner['id'])
        assert credential.login == 'admin'
        assert PASSWORD not in credential.password_hash
        assert verify_password(PASSWORD, credential.password_hash)
        assert db.get(User, owner['id']).telegram_id.startswith('local-owner:')
    application.config.bot_token = ''
    result = sign_in(client, ' ADMIN ')
    assert result.status_code == 200
    body = json_body(result)
    assert body['user']['admin'] and not body['user']['demo']
    assert body['expires_in'] == 3600
    headers = {'Authorization': 'Bearer ' + body['access_token']}
    assert json_body(client.get('/api/v1/admin/me', headers=headers))['owner']
    assert client.get('/api/v1/admin/bookings', headers=headers).status_code == 200
    assert PASSWORD not in str(body) and 'password_hash' not in str(body)
    second = Application(application.config)
    try:
        result = second.auth_password({'login': 'admin', 'password': PASSWORD}, 'new-source')
        assert result['user']['id'] == owner['id']
    finally:
        second.engine.dispose()


def test_salted_passwords_and_no_accidental_overwrite(application):
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second
    assert verify_password(PASSWORD, first) and verify_password(PASSWORD, second)
    assert not verify_password('wrong', first)
    owner = application.administration.setup_password_owner('admin', PASSWORD)
    with pytest.raises(ApiError) as error:
        application.administration.setup_password_owner('attacker', 'Other-password-42')
    assert error.value.status == 409
    assert application.administration.password_login('admin', PASSWORD, 'source')['id'] == owner['id']


def test_wrong_login_and_password_have_same_error_and_attempts_persist(application, client):
    application.administration.setup_password_owner('admin', PASSWORD)
    wrong = sign_in(client, password='wrong')
    unknown = sign_in(client, login='unknown', password='wrong')
    assert wrong.status_code == unknown.status_code == 401
    assert json_body(wrong) == json_body(unknown)
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(AdminLoginAttempt)) == 4
        assert not any('wrong' in row.source for row in db.scalars(select(AdminLoginAttempt)))
    assert client.get('/api/v1/admin/bookings').status_code == 401
    assert client.get('/api/v1/admin/login').status_code != 200


def test_failed_password_attempts_are_limited_across_restart(application):
    application.administration.setup_password_owner('admin', PASSWORD)
    for _ in range(5):
        with pytest.raises(ApiError) as error:
            application.auth_password({'login': 'admin', 'password': 'wrong'}, 'source')
        assert error.value.status == 401
    second = Application(application.config)
    try:
        with pytest.raises(ApiError) as error:
            second.auth_password({'login': 'ADMIN', 'password': PASSWORD}, 'different-source')
        assert error.value.status == 429
    finally:
        second.engine.dispose()


def test_local_owner_can_approve_and_revoke_telegram_staff(application, client):
    application.administration.setup_password_owner('admin', PASSWORD)
    owner_headers = {'Authorization': 'Bearer ' + json_body(sign_in(client))['access_token']}
    staff = application.salon.upsert_user('123456789', 'Staff')
    staff_headers = {'Authorization': 'Bearer ' + make_session(staff['id'], application.config.session_secret)}
    assert client.post('/api/v1/admin/access/request', json={}, headers=staff_headers).status_code == 200
    path = f"/api/v1/admin/access/requests/{staff['id']}"
    assert client.post(path, json={'status': 'approved'}, headers=staff_headers).status_code == 403
    assert client.post(path, json={'status': 'approved'}, headers=owner_headers).status_code == 200
    assert client.get('/api/v1/admin/bookings', headers=staff_headers).status_code == 200
    assert client.get('/api/v1/admin/access/requests', headers=staff_headers).status_code == 403
    assert client.post(path, json={'status': 'rejected'}, headers=owner_headers).status_code == 200
    assert client.get('/api/v1/admin/bookings', headers=staff_headers).status_code == 403


def test_add_password_to_existing_owner_and_reset_preserve_roles(application):
    owner = application.salon.upsert_user('987654321', 'Existing Owner')
    with application.Session.begin() as db:
        db.add(SalonOwner(user_id=owner['id'], created_at='2026-01-01T00:00:00+00:00'))
    assert application.administration.setup_password_owner('admin', PASSWORD)['id'] == owner['id']
    staff = application.salon.upsert_user('123456789', 'Staff')
    application.administration.request(staff['id'])
    application.administration.decide(owner['id'], staff['id'], 'approved')
    assert application.administration.setup_password_owner('new-login', 'Changed-password-42!', reset=True)['id'] == owner['id']
    with pytest.raises(ApiError):
        application.auth_password({'login': 'admin', 'password': PASSWORD}, 'source')
    result = application.auth_password({'login': 'new-login', 'password': 'Changed-password-42!'}, 'source')
    assert result['user']['id'] == owner['id']
    assert application.administration.allowed(staff['id'])
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(SalonOwner)) == 1
        assert db.get(AdminAccess, staff['id']).status == 'approved'
        assert all(PASSWORD not in row.action for row in db.scalars(select(AdminAudit)))


def test_password_session_has_same_one_hour_admin_expiry(application, client):
    owner = application.administration.setup_password_owner('admin', PASSWORD)
    with application.Session() as db:
        version = credential_version(db.get(OwnerCredential, owner['id']).password_hash)
    token = make_session(owner['id'], application.config.session_secret, now=int(time.time()) - 3601, version=version)
    assert client.get('/api/v1/admin/bookings', headers={'Authorization': 'Bearer ' + token}).status_code == 401


def test_local_owner_is_not_used_as_telegram_recipient(application, day):
    owner = application.administration.setup_password_owner('admin', PASSWORD)
    staff = application.salon.upsert_user('123456789', 'Staff')
    application.administration.request(staff['id'])
    application.administration.decide(owner['id'], staff['id'], 'approved')
    customer = application.salon.upsert_user('222222222', 'Customer')
    booking = application.salon.book(customer['id'], 1, 1, day, '10:00')
    application.administration.customer_message(customer['id'], booking['id'], 'Question for staff')
    with application.Session() as db:
        messages = list(db.scalars(select(Outbox).where(Outbox.message.contains('Question for staff'))))
        assert len(messages) == 1 and messages[0].telegram_id == '123456789'


def test_public_http_cannot_create_or_reset_owner(application, client):
    for path in ['/api/v1/owner/setup', '/api/v1/admin/owner/setup', '/api/v1/admin/owner/reset']:
        assert client.post(path, json={'login': 'admin', 'password': PASSWORD}).status_code in (401, 403, 404)
    assert sign_in(client).status_code == 401
    with application.Session() as db:
        assert db.scalar(select(func.count()).select_from(OwnerCredential)) == 0


def test_legacy_owner_telegram_identity_cannot_bypass_password(application, client):
    import hashlib
    import hmac
    import json
    from urllib.parse import urlencode
    owner = application.salon.upsert_user('987654321', 'Existing Owner')
    with application.Session.begin() as db:
        db.add(SalonOwner(user_id=owner['id'], created_at='2026-12-01T00:00:00+00:00'))
    application.administration.setup_password_owner('admin', PASSWORD)
    fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': 987654321, 'first_name': 'Existing Owner'})}
    secret = hmac.new(b'WebAppData', application.config.bot_token.encode(), hashlib.sha256).digest()
    data = '\n'.join(f'{key}={value}' for key, value in sorted(fields.items()))
    fields['hash'] = hmac.new(secret, data.encode(), hashlib.sha256).hexdigest()
    response = client.post('/api/v1/auth/telegram', json={'init_data': urlencode(fields)})
    assert response.status_code == 403
    assert json_body(response)['error']['code'] == 'owner_password_required'
    response = sign_in(client)
    assert response.status_code == 200
    headers = {'Authorization': 'Bearer ' + json_body(response)['access_token']}
    assert client.get('/api/v1/admin/bookings', headers=headers).status_code == 200
