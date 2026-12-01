import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qsl


class ApiError(Exception):
    def __init__(self, status, code, message, details=None):
        self.status, self.code, self.message, self.details = status, code, message, details


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000)
    return f'pbkdf2_sha256$600000${salt.hex()}${digest.hex()}'


def verify_password(password, encoded):
    # Unknown logins do the same expensive work as known ones.
    encoded = encoded or ('pbkdf2_sha256$600000$' + '00' * 16 + '$' + '00' * 32)
    try:
        algorithm, iterations, salt, expected = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or iterations != '600000':
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def verify_init_data(init_data, token, max_age=3600, now=None):
    if not token:
        raise ApiError(503, 'telegram_unconfigured', 'Logowanie Telegram jest chwilowo niedostępne.')
    if not isinstance(init_data, str) or len(init_data) > 16384:
        raise ApiError(401, 'invalid_init_data', 'Nieprawidłowe dane Telegram.')
    pairs = parse_qsl(init_data, keep_blank_values=True)
    if len({key for key, _ in pairs}) != len(pairs):
        raise ApiError(401, 'invalid_init_data', 'Powtórzone pola Telegram.')
    fields = dict(pairs)
    supplied_hash = fields.pop('hash', '')
    if len(supplied_hash) != 64 or any(c not in '0123456789abcdef' for c in supplied_hash):
        raise ApiError(401, 'invalid_init_data', 'Nieprawidłowy podpis Telegram.')
    # signature remains in the HMAC data-check-string; only hash is excluded.
    secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
    data = '\n'.join(f'{key}={value}' for key, value in sorted(fields.items()))
    expected = hmac.new(secret, data.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied_hash):
        raise ApiError(401, 'invalid_init_data', 'Nie udało się potwierdzić tożsamości Telegram.')
    try:
        auth_date = int(fields['auth_date'])
        age = int(now if now is not None else time.time()) - auth_date
        if age < -30 or age > max_age:
            raise ValueError('expired')
        user = json.loads(fields['user'])
        if type(user['id']) is not int or user['id'] <= 0 or not isinstance(user['first_name'], str) or not user['first_name'].strip():
            raise ValueError('user')
        return {'telegram_id': str(user['id']), 'name': user['first_name'][:100], 'username': str(user.get('username', ''))[:100]}
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise ApiError(401, 'expired_init_data', 'Sesja Telegram wygasła. Otwórz aplikację ponownie.')


def credential_version(password_hash):
    return hashlib.sha256(password_hash.encode()).hexdigest()


def make_session(user_id, secret, now=None, *, version=''):
    body = f'{user_id}:{int(now if now is not None else time.time())}'
    if version:
        body += ':' + version
    encoded = base64.urlsafe_b64encode(body.encode()).decode().rstrip('=')
    digest = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    return f'{encoded}.{digest}'


def verify_session(token, secret, now=None, max_age=43200, *, version=None):
    try:
        encoded, supplied = token.split('.')
        expected = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            raise ValueError()
        parts = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)).decode().split(':')
        if len(parts) not in (2, 3):
            raise ValueError()
        user_id, issued = parts[:2]
        actual_version = parts[2] if len(parts) == 3 else ''
        if version is not None and not hmac.compare_digest(actual_version, version):
            raise ValueError()
        age = int(now if now is not None else time.time()) - int(issued)
        if age < -30 or age > max_age:
            raise ValueError()
        if int(user_id) <= 0:
            raise ValueError()
        return int(user_id)
    except (ValueError, TypeError, UnicodeError):
        raise ApiError(401, 'unauthorized', 'Zaloguj się ponownie, aby zarządzać wizytami.')

