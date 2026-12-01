"""Shared application boundary for FastAPI and the offline review server."""
import uuid
from .config import settings
from .models import make_database
from .schemas import AccessDecision, ContactMessage, DayOffEdit, PasswordLogin, PhotoUpload, TherapistEdit, BookingCreate, HoldCreate, PolicyEdit, PresetEdit, QuoteCreate, ScheduleEdit, TelegramAuth, ZoneCreate, ZoneEdit
from .administration import Administration
from .security import ApiError, make_session, verify_init_data, verify_session
from .seed import seed
from .services import Salon


class Application:
    def __init__(self, config=settings):
        self.config = config
        self.engine, self.Session = make_database(config.database_url)
        seed(self.Session)
        self.salon = Salon(self.Session)
        self.administration = Administration(self)

    def auth_result(self, user):
        version = user.pop('_credential_version', '')
        user['admin'] = self.is_admin_user(user['id'])
        return {'access_token': make_session(user['id'], self.config.session_secret, version=version), 'token_type': 'bearer', 'expires_in': 43200, 'user': user}

    def auth_telegram(self, payload):
        data = TelegramAuth.model_validate(payload)
        user = verify_init_data(data.init_data, self.config.bot_token, self.config.init_data_max_age)
        account = self.salon.upsert_user(**user)
        if self.administration.password_required(account['id']):
            raise ApiError(403, 'owner_password_required', 'Wlasciciel loguje sie loginem i haslem. Otworz /admin.')
        return self.auth_result(account)

    def auth_demo(self, host):
        if self.config.app_env != 'development' or not self.config.allow_demo or host not in ('127.0.0.1', '::1', 'localhost', 'testclient'):
            raise ApiError(403, 'demo_disabled', 'Tryb demonstracyjny jest dostępny tylko lokalnie.')
        return self.auth_result(self.salon.upsert_user('demo:' + uuid.uuid4().hex, 'Gość'))

    def auth_password(self, payload, host):
        data = PasswordLogin.model_validate(payload)
        user = self.administration.password_login(data.login, data.password, host)
        return self.auth_result(user) | {'expires_in': 3600}

    def user_id(self, authorization):
        if not authorization.startswith('Bearer '):
            raise ApiError(401, 'unauthorized', 'Zaloguj sie, aby kontynuowac.')
        user_id = verify_session(authorization[7:], self.config.session_secret)
        self.administration.validate_session(user_id, authorization[7:])
        self.salon.user(user_id)
        return user_id

    def is_admin_user(self, user_id):
        return self.administration.allowed(user_id)

    def require_admin(self, authorization):
        user_id = self.user_id(authorization)
        verify_session(authorization[7:], self.config.session_secret, max_age=3600)
        if not self.is_admin_user(user_id):
            raise ApiError(403, 'admin_required', 'Brak uprawnien administratora.')
        return user_id

    @staticmethod
    def resource_id(value):
        try:
            return int(value)
        except ValueError:
            raise ApiError(404, 'not_found', 'Nie znaleziono zasobu.')

    def admin_dispatch(self, method, path, payload, query, authorization):
        user_id = self.user_id(authorization)
        if path == '/admin/access' and method == 'GET':
            return self.administration.status(user_id), 200
        if path == '/admin/access/request' and method == 'POST':
            return self.administration.request(user_id), 200
        actor_id = self.require_admin(authorization)
        if method == 'GET':
            if path == '/admin/me':
                return self.administration.status(actor_id), 200
            if path == '/admin/therapists':
                return self.salon.therapists(admin=True), 200
            if path == '/admin/days-off':
                return self.salon.days_off(), 200
            if path == '/admin/access/requests':
                return self.administration.requests(actor_id), 200
            if path == '/admin/audit':
                return self.administration.history(), 200
            if path == '/admin/zones':
                return self.salon.zones(admin=True), 200
            if path == '/admin/presets':
                return self.salon.catalog(admin=True), 200
            if path == '/admin/settings':
                return self.salon.policy(), 200
            if path == '/admin/bookings':
                offset, limit = self.resource_id(query.get('offset', 0)), self.resource_id(query.get('limit', 100))
                if offset < 0 or not 1 <= limit <= 1000:
                    raise ApiError(422, 'validation_error', 'Nieprawidlowa strona wynikow.')
                return self.salon.visits(date=query.get('date'), offset=offset, limit=limit), 200
            if path == '/admin/schedules':
                return self.salon.schedules(), 200
        if method == 'POST':
            self.administration.audit(actor_id, path)
            if path.startswith('/admin/access/requests/'):
                return self.administration.decide(actor_id, self.resource_id(path.split('/')[-1]), AccessDecision.model_validate(payload).status), 200
            if path == '/admin/therapists':
                return self.salon.save_therapist(TherapistEdit.model_validate(payload).model_dump()), 201
            if path.startswith('/admin/therapists/'):
                tid = self.resource_id(path.split('/')[3])
                if path.endswith('/photo'):
                    return self.administration.photo(tid, PhotoUpload.model_validate(payload).image), 200
                return self.salon.save_therapist(TherapistEdit.model_validate(payload).model_dump(), tid), 200
            if path == '/admin/days-off':
                return self.salon.save_day_off(DayOffEdit.model_validate(payload).model_dump()), 200
            if path.startswith('/admin/bookings/') and path.endswith('/message'):
                return self.administration.message(actor_id, path.split('/')[-2], ContactMessage.model_validate(payload).message), 202
            if path == '/admin/zones':
                return self.salon.save_zone(ZoneCreate.model_validate(payload).model_dump()), 201
            if path.startswith('/admin/zones/'):
                return self.salon.save_zone(ZoneEdit.model_validate(payload).model_dump(), path.split('/')[-1]), 200
            if path == '/admin/presets':
                return self.salon.save_preset(PresetEdit.model_validate(payload).model_dump()), 201
            if path.startswith('/admin/presets/'):
                try:
                    sid = int(path.split('/')[-1])
                except ValueError:
                    raise ApiError(404, 'not_found', 'Nie znaleziono presetu.')
                return self.salon.save_preset(PresetEdit.model_validate(payload).model_dump(), sid), 200
            if path == '/admin/settings':
                return self.salon.save_policy(PolicyEdit.model_validate(payload).model_dump()), 200
            if path == '/admin/schedules':
                return self.salon.save_schedule(ScheduleEdit.model_validate(payload).model_dump()), 200
            if path.startswith('/admin/bookings/') and path.endswith('/cancel'):
                return self.salon.cancel(None, path.split('/')[-2], admin=True), 200
        raise ApiError(404, 'not_found', 'Nie znaleziono zasobu administratora.')

    def dispatch(self, method, path, payload=None, query=None, authorization='', host=''):
        query = query or {}
        if method == 'POST' and path == '/admin/login':
            return self.auth_password(payload, host), 200
        if path.startswith('/admin/') or path == '/admin':
            return self.admin_dispatch(method, path, payload, query, authorization)
        if method == 'GET':
            if path == '/health':
                with self.engine.connect() as db:
                    from sqlalchemy import text
                    db.execute(text('SELECT 1'))
                return {'status': 'ok', 'version': '1.0.0'}, 200
            if path == '/config':
                return {'demo_available': self.config.app_env == 'development' and self.config.allow_demo and host in ('127.0.0.1', '::1', 'localhost', 'testclient'),
                    'bot_username': 'MassageServicesSystem_bot', 'timezone': 'Europe/Warsaw', 'currency': 'PLN', 'seed_data': True,
                    'custom_service_id': self.salon.custom_service_id(), 'policy': self.salon.policy()}, 200
            if path == '/zones':
                return self.salon.zones(), 200
            if path == '/massages':
                return self.salon.catalog(query.get('zone')), 200
            if path == '/therapists':
                return self.salon.therapists(), 200
            if path == '/availability':
                try:
                    sid, tid = int(query['service_id']), int(query['therapist_id'])
                    date = query['date']
                except (KeyError, ValueError, TypeError):
                    raise ApiError(422, 'validation_error', 'Wybierz masaż, masażystę i datę.')
                zones = query.get('zone_ids')
                user_id = self.user_id(authorization) if authorization else None
                return self.salon.availability(sid, tid, date, zones.split(',') if zones is not None else None, user_id), 200
        if method == 'POST' and path == '/quote':
            return self.salon.quote(**QuoteCreate.model_validate(payload).model_dump()), 200
        if method == 'POST' and path == '/holds':
            return self.salon.hold(self.user_id(authorization), **HoldCreate.model_validate(payload).model_dump()), 201
        if method == 'POST' and path.startswith('/holds/') and path.endswith('/release'):
            return self.salon.release_hold(self.user_id(authorization), path.split('/')[-2]), 200
        if method == 'POST' and path == '/auth/telegram':
            return self.auth_telegram(payload), 200
        if method == 'POST' and path == '/auth/demo':
            return self.auth_demo(host), 200
        if method == 'GET' and path == '/me':
            user_id = self.user_id(authorization)
            return self.salon.user(user_id) | {'admin': self.is_admin_user(user_id)}, 200
        if method == 'GET' and path == '/bookings':
            return self.salon.visits(self.user_id(authorization)), 200
        if method == 'POST' and path == '/bookings':
            user_id = self.user_id(authorization)
            data = BookingCreate.model_validate(payload)
            return self.salon.book(user_id, **data.model_dump()), 201
        if method == 'POST' and path.startswith('/bookings/') and path.endswith('/cancel'):
            booking_id = path[len('/bookings/'):-len('/cancel')]
            return self.salon.cancel(self.user_id(authorization), booking_id), 200
        raise ApiError(404, 'not_found', 'Nie znaleziono żądanego zasobu.')


def error_json(error):
    return {'error': {'code': error.code, 'message': error.message, 'details': error.details}}

