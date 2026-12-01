"""Console-only owner registration, approved Telegram staff, and metadata-only audit."""
import base64
import binascii
import datetime as dt
import hashlib
import io
import secrets
import time
import warnings
from sqlalchemy import delete, func, select
from .config import ROOT
from .models import AdminAccess, AdminAudit, AdminLoginAttempt, Booking, Outbox, OwnerCredential, SalonOwner, SalonSettings, Therapist, User
from .schemas import OwnerCredentials
from .security import ApiError, credential_version, hash_password, verify_password, verify_session


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class Administration:
    def __init__(self, application):
        self.app = application

    def owner(self, user_id):
        with self.app.Session() as db:
            user = db.get(User, user_id)
            return bool(user and db.get(SalonOwner, user_id) and
                        db.get(OwnerCredential, user_id))

    def setup_password_owner(self, login, password, reset=False):
        """Server console only; never allow public signup to grant ownership."""
        data = OwnerCredentials.model_validate({'login': login, 'password': password})
        encoded = hash_password(data.password)
        with self.app.salon.write() as db:
            credential = db.scalar(select(OwnerCredential))
            if credential:
                if not reset:
                    raise ApiError(409, 'owner_configured', 'Login wlasciciela jest juz skonfigurowany. Uzyj --reset, aby go zmienic.')
                credential.login, credential.password_hash = data.login, encoded
                user_id = credential.user_id
            else:
                user_id = db.scalar(select(SalonOwner.user_id).order_by(SalonOwner.user_id).limit(1))
                if user_id is None:
                    user = User(telegram_id='local-owner:' + secrets.token_hex(16), name='Wlasciciel', username='')
                    db.add(user)
                    db.flush()
                    user_id = user.id
                    db.add(SalonOwner(user_id=user_id, created_at=stamp()))
                    db.flush()
                db.add(OwnerCredential(user_id=user_id, login=data.login, password_hash=encoded))
            setup = db.get(SalonSettings, 'owner_setup')
            if setup:
                db.delete(setup)
            db.add(AdminAudit(user_id=user_id, action='/setup/owner-password', created_at=stamp()))
        return self.app.salon.user(user_id)

    def password_login(self, login, password, source):
        keys = ['login:source:' + hashlib.sha256(source.encode()).hexdigest(),
                'login:account:' + hashlib.sha256(login.encode()).hexdigest()]
        user_id, version = None, ''
        with self.app.salon.write() as db:
            self._limit(db, keys[0], 10, 900)
            self._limit(db, keys[1], 5, 900)
            credential = db.scalar(select(OwnerCredential).where(OwnerCredential.login == login))
            valid = verify_password(password, credential.password_hash if credential else None)
            if valid and credential and db.get(SalonOwner, credential.user_id):
                user_id = credential.user_id
                version = credential_version(credential.password_hash)
                db.execute(delete(AdminLoginAttempt).where(AdminLoginAttempt.source.in_(keys)))
                db.add(AdminAudit(user_id=user_id, action='/auth/password', created_at=stamp()))
        if user_id is None:
            raise ApiError(401, 'invalid_credentials', 'Nieprawidlowy login lub haslo.')
        return self.app.salon.user(user_id) | {'_credential_version': version}

    def password_required(self, user_id):
        with self.app.Session() as db:
            return db.get(OwnerCredential, user_id) is not None

    def validate_session(self, user_id, token):
        with self.app.Session() as db:
            credential = db.get(OwnerCredential, user_id)
            version = credential_version(credential.password_hash) if credential else ''
        verify_session(token, self.app.config.session_secret, version=version)

    def allowed(self, user_id):
        if self.owner(user_id):
            return True
        with self.app.Session() as db:
            user, grant = db.get(User, user_id), db.get(AdminAccess, user_id)
            return bool(user and user.telegram_id.isdecimal() and grant and grant.status == 'approved')

    def status(self, user_id):
        with self.app.Session() as db:
            user = db.get(User, user_id)
            grant = db.get(AdminAccess, user_id)
            return {'admin': self.allowed(user_id), 'owner': self.owner(user_id),
                    'password_login': db.get(OwnerCredential, user_id) is not None,
                    'status': grant.status if grant else 'none', 'demo': user.telegram_id.startswith('demo:')}

    def request(self, user_id):
        with self.app.salon.write() as db:
            user = db.get(User, user_id)
            if not user.telegram_id.isdecimal():
                raise ApiError(403, 'telegram_required', 'Wniosek wymaga potwierdzonego konta Telegram.')
            if not db.get(AdminAccess, user_id):
                db.add(AdminAccess(user_id=user_id, status='pending', requested_at=stamp()))
        return self.status(user_id)

    def requests(self, user_id):
        if not self.owner(user_id):
            raise ApiError(403, 'owner_required', 'Tylko wlasciciel zatwierdza dostep do panelu.')
        with self.app.Session() as db:
            return [{'user_id': a.user_id, 'name': u.name, 'status': a.status, 'requested_at': a.requested_at}
                    for a, u in db.execute(select(AdminAccess, User).join(User).order_by(AdminAccess.requested_at.desc()).limit(500))]

    def decide(self, actor_id, target_id, status):
        if not self.owner(actor_id):
            raise ApiError(403, 'owner_required', 'Tylko wlasciciel zatwierdza dostep do panelu.')
        with self.app.salon.write() as db:
            grant = db.get(AdminAccess, target_id)
            if not grant:
                raise ApiError(404, 'not_found', 'Nie znaleziono wniosku.')
            grant.status = status
        return {'status': status}

    def audit(self, user_id, action):
        # Never store request bodies, messages, tokens or customer notes in logs.
        with self.app.salon.write() as db:
            db.add(AdminAudit(user_id=user_id, action=action[:200], created_at=stamp()))

    def history(self):
        with self.app.Session() as db:
            return [{'id': a.id, 'actor': u.name, 'action': a.action, 'created_at': a.created_at}
                    for a, u in db.execute(select(AdminAudit, User).join(User).order_by(AdminAudit.id.desc()).limit(100))]

    def message(self, actor_id, booking_id, message):
        message = message.strip()
        if not message:
            raise ApiError(422, 'invalid_message', 'Wpisz wiadomosc.')
        with self.app.salon.write() as db:
            booking = db.get(Booking, booking_id)
            if not booking:
                raise ApiError(404, 'not_found', 'Nie znaleziono wizyty.')
            user = db.get(User, booking.user_id)
            if not user.telegram_id.isdecimal():
                raise ApiError(409, 'demo_contact', 'Konto demonstracyjne nie odbiera wiadomosci Telegram.')
            self._limit(db, 'message:' + str(actor_id), 20, 3600)
            db.add(Outbox(telegram_id=user.telegram_id,
                         message=f'Wiadomosc z salonu · wizyta {booking.id}\n\n{message}\n\nOdpowiedz: /kontakt {booking.id} Twoja wiadomosc'))
        return {'queued': True}

    @staticmethod
    def _limit(db, key, maximum, window):
        from sqlalchemy import delete
        now = int(time.time())
        db.execute(delete(AdminLoginAttempt).where(AdminLoginAttempt.attempted_at < now - 3600))
        count = db.scalar(select(func.count()).select_from(AdminLoginAttempt).where(
            AdminLoginAttempt.source == key, AdminLoginAttempt.attempted_at > now - window))
        if count >= maximum:
            raise ApiError(429, 'rate_limited', 'Za duzo prob. Sprobuj ponownie pozniej.')
        db.add(AdminLoginAttempt(source=key, attempted_at=now))

    def customer_message(self, user_id, booking_id, message):
        with self.app.salon.write() as db:
            booking = db.get(Booking, booking_id)
            if not booking or booking.user_id != user_id:
                raise ApiError(404, 'not_found', 'Nie znaleziono Twojej wizyty.')
            recipients = set(db.scalars(select(User.telegram_id).join(SalonOwner)))
            recipients |= set(db.scalars(select(User.telegram_id).join(AdminAccess).where(AdminAccess.status == 'approved')))
            recipients = {recipient for recipient in recipients if recipient.isdecimal()}
            if not recipients:
                raise ApiError(503, 'contact_unavailable', 'Kontakt z salonem jest chwilowo niedostepny.')
            self._limit(db, 'customer:' + str(user_id), 5, 3600)
            user = db.get(User, user_id)
            for recipient in recipients:
                db.add(Outbox(telegram_id=recipient, message=f'Kontakt · wizyta {booking.id}\n{user.name}\n\n{message[:1500]}\n\nOdpowiedz w panelu salonu.'))
        return {'queued': True}

    def photo(self, therapist_id, encoded):
        from PIL import Image, ImageOps, UnidentifiedImageError
        try:
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) > 2_000_000:
                raise ValueError()
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as original:
                    if original.format not in ('JPEG', 'PNG', 'WEBP') or original.width * original.height > 8_000_000:
                        raise ValueError()
                    image = ImageOps.exif_transpose(original).convert('RGB')
                    image = ImageOps.fit(image, (512, 512))
                    target = io.BytesIO()
                    image.save(target, 'WEBP', quality=82, method=6)
            data = target.getvalue()
        except (ValueError, binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ApiError(422, 'invalid_photo', 'Wybierz JPG, PNG lub WebP do 2 MB i 8 megapikseli.')
        filename = hashlib.sha256(data).hexdigest()[:32] + '.webp'
        with self.app.salon.write() as db:
            therapist = db.get(Therapist, therapist_id)
            if not therapist:
                raise ApiError(404, 'not_found', 'Nie znaleziono masazysty.')
            directory = ROOT / 'data' / 'public' / 'photos'
            directory.mkdir(parents=True, exist_ok=True)
            (directory / filename).write_bytes(data)
            therapist.photo_url = '/photos/' + filename
        return {'photo_url': '/photos/' + filename}
