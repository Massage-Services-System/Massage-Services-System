"""Password hashing and short-lived administrator sessions, separate from user sessions."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from .security import ApiError


def hash_password(password):
    if not 12 <= len(password) <= 256:
        raise ValueError('Hasło musi mieć od 12 do 256 znaków.')
    salt = secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()
    return f'pbkdf2_sha256$600000${salt}${result}'


def verify_password(password, encoded):
    try:
        algorithm, rounds, salt, digest = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or not 100000 <= int(rounds) <= 1000000:
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), int(rounds)).hex()
        return hmac.compare_digest(actual, digest)
    except (ValueError, TypeError, AttributeError):
        return False


def admin_secret(config):
    return (config.session_secret + ':admin:' + config.admin_password_hash).encode()


def make_admin_session(config):
    payload = base64.urlsafe_b64encode(json.dumps({'iat': int(time.time()), 'nonce': secrets.token_hex(12)}).encode()).decode().rstrip('=')
    signature = hmac.new(admin_secret(config), payload.encode(), hashlib.sha256).hexdigest()
    return 'admin.' + payload + '.' + signature


def verify_admin_session(token, config):
    try:
        prefix, payload, supplied = token.split('.')
        expected = hmac.new(admin_secret(config), payload.encode(), hashlib.sha256).hexdigest()
        if prefix != 'admin' or not config.admin_password_hash or not hmac.compare_digest(supplied, expected):
            raise ValueError()
        issued = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['iat']
        if not 0 <= time.time() - issued <= 3600:
            raise ValueError()
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ApiError(401, 'admin_unauthorized', 'Zaloguj się do panelu administratora.')
