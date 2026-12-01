import hashlib
import hmac
import json
import time
from urllib.parse import urlencode
import pytest
from app.security import ApiError, make_session, verify_init_data, verify_session
from conftest import json_body


def signed(token, fields):
    data = '\n'.join(f'{k}={v}' for k, v in sorted(fields.items()))
    secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
    return urlencode(fields | {'hash': hmac.new(secret, data.encode(), hashlib.sha256).hexdigest()})


def user_fields(age=0):
    return {'auth_date': str(int(time.time()) - age), 'query_id': 'test-query', 'user': json.dumps({'id': 7654321, 'first_name': 'Bohdan', 'username': 'test_user'})}


def test_valid_auth_and_idempotent_user(application):
    data = signed(application.config.bot_token, user_fields())
    one = application.auth_telegram({'init_data': data})
    two = application.auth_telegram({'init_data': data})
    assert one['user']['id'] == two['user']['id']
    assert one['user']['name'] == 'Bohdan'
    assert application.user_id('Bearer ' + one['access_token']) == one['user']['id']


@pytest.mark.parametrize('age', [3601, 86400, -600])
def test_expired_or_future_init_data(application, age):
    with pytest.raises(ApiError) as error:
        application.auth_telegram({'init_data': signed(application.config.bot_token, user_fields(age))})
    assert error.value.status == 401


def test_tampered_init_data(application):
    data = signed(application.config.bot_token, user_fields()).replace('Bohdan', 'Attacker')
    with pytest.raises(ApiError) as error:
        application.auth_telegram({'init_data': data})
    assert error.value.status == 401


def test_duplicate_fields_rejected(application):
    data = signed(application.config.bot_token, user_fields()) + '&auth_date=1'
    with pytest.raises(ApiError):
        application.auth_telegram({'init_data': data})


@pytest.mark.parametrize('hash_value', ['підпис', 'A' * 64, 'x' * 64, ''])
def test_malformed_hash_is_unauthorized(application, hash_value):
    data = urlencode(user_fields() | {'hash': hash_value})
    with pytest.raises(ApiError) as error:
        application.auth_telegram({'init_data': data})
    assert error.value.status == 401


@pytest.mark.parametrize('token', ['', 'bad', 'eA.invalid', '.....', '!!!!.xxxx'])
def test_invalid_session(token):
    with pytest.raises(ApiError) as error:
        verify_session(token, 'test')
    assert error.value.status == 401


def test_session_expiry():
    token = make_session(1, 'secret', now=100)
    assert verify_session(token, 'secret', now=101) == 1
    with pytest.raises(ApiError):
        verify_session(token, 'secret', now=43301)


def test_demo_cannot_be_used_remotely_or_in_production(application):
    with pytest.raises(ApiError):
        application.auth_demo('8.8.8.8')
    application.config.app_env = 'production'
    with pytest.raises(ApiError):
        application.auth_demo('127.0.0.1')


def test_missing_session_rejected(client):
    result = client.get('/api/v1/bookings')
    assert result.status_code == 401
    assert json_body(result)['error']['code'] == 'unauthorized'

