import hashlib
import json
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from getpass import GetPassWarning
from threading import Barrier
from sqlalchemy import func, select
import pytest
from pydantic import ValidationError
from app import owner_setup
from app.api import Application
from app.bot import process_update
from app.models import OwnerCredential, SalonOwner, SalonSettings
from app.security import ApiError, make_session
from conftest import json_body

PASSWORD = 'Console-owner-password-42!'


def console(monkeypatch, application, passwords, login='admin'):
    monkeypatch.setattr(owner_setup, 'Application', lambda: application)
    monkeypatch.setattr(owner_setup.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(owner_setup.sys.stdout, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda prompt: login)
    answers = iter(passwords)
    monkeypatch.setattr(owner_setup, 'getpass', lambda prompt: next(answers))


def owner_count(application):
    with application.Session() as db:
        return db.scalar(select(func.count()).select_from(SalonOwner))


def test_console_registers_owner_without_printing_password(application, monkeypatch, capsys):
    console(monkeypatch, application, [PASSWORD, PASSWORD])
    assert owner_setup.main([]) == 0
    output = capsys.readouterr().out
    assert PASSWORD not in output and 'pbkdf2' not in output
    assert owner_count(application) == 1
    result = application.auth_password({'login': 'admin', 'password': PASSWORD}, 'console-test')
    assert application.user_id('Bearer ' + result['access_token']) == result['user']['id']
    assert result['user']['admin']


def test_console_refuses_piped_input_before_opening_database(monkeypatch, capsys):
    monkeypatch.setattr(owner_setup.sys.stdin, 'isatty', lambda: False)
    monkeypatch.setattr(owner_setup, 'Application', lambda: pytest.fail('must not open the database'))
    assert owner_setup.main([]) == 1
    assert 'interactive server console' in capsys.readouterr().out


def test_console_never_falls_back_to_visible_password(application, monkeypatch, capsys):
    console(monkeypatch, application, [])
    def insecure_input(prompt):
        warnings.warn('No secure terminal', GetPassWarning)
        pytest.fail('must not read or echo the password after this warning')
    monkeypatch.setattr(owner_setup, 'getpass', insecure_input)
    assert owner_setup.main([]) == 1
    assert owner_count(application) == 0
    assert 'Hidden password input is unavailable' in capsys.readouterr().out


def test_password_mismatch_does_not_register_owner(application, monkeypatch):
    console(monkeypatch, application, [PASSWORD, 'Different-password-42!'])
    assert owner_setup.main([]) == 1
    assert owner_count(application) == 0


@pytest.mark.parametrize('password', ['short', ' ' * 20])
def test_weak_console_password_never_creates_owner(application, password):
    with pytest.raises(ValidationError):
        application.administration.setup_password_owner('admin', password)
    assert owner_count(application) == 0


def test_only_one_concurrent_console_registration_succeeds(application):
    second = Application(application.config)
    barrier = Barrier(2)
    def register(pair):
        administration, login = pair
        barrier.wait(timeout=5)
        try:
            administration.setup_password_owner(login, PASSWORD)
            return 200
        except ApiError as error:
            return error.status
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(register, [(application.administration, 'first'), (second.administration, 'second')])) == [200, 409]
        assert owner_count(application) == 1
        with application.Session() as db:
            assert db.scalar(select(func.count()).select_from(OwnerCredential)) == 1
    finally:
        second.engine.dispose()


def test_telegram_cannot_claim_owner_even_with_an_old_valid_code(application):
    code = 'legacy-valid-pairing-code'
    with application.Session.begin() as db:
        db.add(SalonSettings(key='owner_setup', value=json.dumps({
            'digest': hashlib.sha256(code.encode()).hexdigest(), 'expires_at': int(time.time()) + 600})))
    class FakeTelegram:
        def __init__(self):
            self.messages = []
        def call(self, method, **payload):
            self.messages.append(payload)
    bot = FakeTelegram()
    message = {'text': '/owner ' + code, 'chat': {'type': 'private', 'id': 123456789},
               'from': {'id': 123456789, 'first_name': 'Visitor', 'is_bot': False}}
    process_update(bot, application, {'message': message})
    assert owner_count(application) == 0
    assert len(bot.messages) == 1 and 'REGISTER_OWNER.cmd' in bot.messages[0]['text']
    assert code not in bot.messages[0]['text']
    assert not hasattr(application.administration, 'claim_owner')
    assert not hasattr(application.administration, 'issue_owner_setup')


@pytest.mark.parametrize('actor', ['guest', 'demo', 'staff', 'owner'])
def test_no_http_registration_or_reset_for_any_role(application, client, actor):
    application.administration.setup_password_owner('admin', PASSWORD)
    headers = {}
    if actor == 'owner':
        result = application.auth_password({'login': 'admin', 'password': PASSWORD}, 'test')
        headers = {'Authorization': 'Bearer ' + result['access_token']}
    elif actor in ('demo', 'staff'):
        user = application.salon.upsert_user('demo:test' if actor == 'demo' else '123456789', actor)
        headers = {'Authorization': 'Bearer ' + make_session(user['id'], application.config.session_secret)}
        if actor == 'staff':
            owner = application.administration.password_login('admin', PASSWORD, 'test')
            application.administration.request(user['id'])
            application.administration.decide(owner['id'], user['id'], 'approved')
    paths = ['/api/v1/auth/register', '/api/v1/register', '/api/v1/owner/setup', '/api/v1/admin/register',
             '/api/v1/admin/owner/setup', '/api/v1/admin/owner/reset',
             '/REGISTER_OWNER.cmd', '/SETUP_OWNER.cmd', '/app/owner_setup.py']
    with application.Session() as db:
        before = db.scalar(select(OwnerCredential)).password_hash
    for path in paths:
        for method in ('get', 'post'):
            arguments = {'headers': headers}
            if method == 'post':
                arguments['json'] = {'login': 'attacker', 'password': 'Attacker-password-42!', 'owner': True}
            response = getattr(client, method)(path, **arguments)
            assert response.status_code in (401, 403, 404, 405)
    with application.Session() as db:
        assert db.scalar(select(OwnerCredential)).password_hash == before
    assert owner_count(application) == 1


def test_console_reset_revokes_existing_sessions_and_preserves_owner(application, client, monkeypatch, capsys):
    owner = application.administration.setup_password_owner('admin', PASSWORD)
    old = application.auth_password({'login': 'admin', 'password': PASSWORD}, 'test')['access_token']
    changed = 'Changed-owner-password-42!'
    console(monkeypatch, application, [changed, changed], login='new-login')
    assert owner_setup.main(['--reset']) == 0
    assert changed not in capsys.readouterr().out
    for path in ['/api/v1/me', '/api/v1/admin/me', '/api/v1/admin/bookings']:
        assert client.get(path, headers={'Authorization': 'Bearer ' + old}).status_code == 401
    assert client.post('/api/v1/admin/login', json={'login': 'admin', 'password': PASSWORD}).status_code == 401
    response = client.post('/api/v1/admin/login', json={'login': 'new-login', 'password': changed})
    assert response.status_code == 200 and json_body(response)['user']['id'] == owner['id']
    headers = {'Authorization': 'Bearer ' + json_body(response)['access_token']}
    assert client.get('/api/v1/admin/bookings', headers=headers).status_code == 200
    assert owner_count(application) == 1


def test_pre_password_session_cannot_access_owner_account(application, client):
    owner = application.administration.setup_password_owner('admin', PASSWORD)
    unversioned = make_session(owner['id'], application.config.session_secret)
    assert client.get('/api/v1/admin/bookings', headers={'Authorization': 'Bearer ' + unversioned}).status_code == 401
