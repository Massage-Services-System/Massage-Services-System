"""Run: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"""
import logging
import json
import re
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.exceptions import HTTPException
from pydantic import ValidationError
from .api import Application, error_json
from .config import ROOT, settings
from .schemas import AuthResponse, AvailabilityView, BookingCreate, BookingView, ErrorResponse, HoldCreate, PasswordLogin, QuoteCreate, ServiceView, TelegramAuth, TherapistView, UserView, ZoneView
from .security import ApiError

application = Application()
app = FastAPI(title='Massage Services System', version='1.0.0', description='Telegram Mini App • Black & Gold • Zespół 3',
    responses={400: {'model': ErrorResponse}, 401: {'model': ErrorResponse}, 403: {'model': ErrorResponse}, 404: {'model': ErrorResponse}, 409: {'model': ErrorResponse}, 422: {'model': ErrorResponse}})
app.add_middleware(GZipMiddleware, minimum_size=1000)
origins = [value.strip() for value in settings.cors_origins.split(',') if value.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=['GET', 'POST'], allow_headers=['Authorization', 'Content-Type'])


@app.middleware('http')
async def security_headers(request, call_next):
    if request.method == 'POST':
        limit = 2_900_000 if request.url.path.endswith('/photo') else 32768
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > limit:
                return JSONResponse(error_json(ApiError(413, 'body_too_large', 'Plik lub formularz jest za duzy.')), status_code=413, headers={'Cache-Control': 'no-store'})
        request._body = bytes(data)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
    if request.url.path.startswith('/api/') or request.url.path == '/assets/runtime-config.js':
        response.headers['Cache-Control'] = 'no-store'
    elif request.url.path.startswith(('/assets/', '/photos/')) and request.url.path != '/assets/runtime-config.js':
        immutable = bool(re.search(r'[.-][a-f0-9]{12,64}\.', request.url.path) or request.url.path.startswith('/photos/'))
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable' if immutable else 'public, max-age=3600, must-revalidate'
    else:
        response.headers['Cache-Control'] = 'no-cache'
    if settings.app_env == 'production':
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    return response


@app.exception_handler(ApiError)
async def api_error(request, exc):
    return JSONResponse(error_json(exc), status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(error_json(ApiError(422, 'validation_error', 'Sprawdź dane formularza.', [{'field': '.'.join(map(str, e['loc'])), 'message': e['msg']} for e in exc.errors()])), status_code=422)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(error_json(ApiError(exc.status_code, 'http_error', 'Nie znaleziono zasobu.' if exc.status_code == 404 else 'Żądanie nie jest obsługiwane.')), status_code=exc.status_code)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logging.getLogger(__name__).error('Request failed (%s)', type(exc).__name__)
    return JSONResponse(error_json(ApiError(500, 'internal_error', 'Nie udało się wykonać operacji. Spróbuj ponownie.')), status_code=500)


def authenticated(authorization: str = Header(default='')):
    return application.user_id(authorization)


def demo_host(request):
    forwarded = ('forwarded', 'x-forwarded-for', 'x-forwarded-host', 'cf-connecting-ip')
    if request.url.hostname not in ('127.0.0.1', 'localhost', '::1', 'testserver') or any(key in request.headers for key in forwarded):
        return ''
    return request.client.host


@app.get('/api/v1/health', tags=['System'])
def health():
    return application.dispatch('GET', '/health')[0]


@app.get('/api/v1/config', tags=['System'])
def config(request: Request):
    return application.dispatch('GET', '/config', host=demo_host(request))[0]


@app.post('/api/v1/auth/telegram', response_model=AuthResponse, tags=['Auth'])
def telegram_login(payload: TelegramAuth):
    return application.auth_telegram(payload.model_dump())


@app.post('/api/v1/auth/demo', response_model=AuthResponse, tags=['Auth'])
def demo_login(request: Request):
    return application.auth_demo(demo_host(request))


@app.get('/api/v1/me', response_model=UserView, tags=['Auth'])
def me(user_id: int = Depends(authenticated)):
    return application.salon.user(user_id) | {'admin': application.is_admin_user(user_id)}


@app.get('/api/v1/zones', response_model=list[ZoneView], tags=['Catalog'])
def zones():
    return application.salon.zones()


@app.get('/api/v1/massages', response_model=list[ServiceView], tags=['Catalog'])
def massages(zone: str | None = None):
    return application.salon.catalog(zone)


@app.get('/api/v1/therapists', response_model=list[TherapistView], tags=['Catalog'])
def therapists():
    return application.salon.therapists()


@app.get('/api/v1/availability', response_model=AvailabilityView, tags=['Bookings'])
def availability(service_id: int = Query(gt=0), therapist_id: int = Query(gt=0), date: str = Query(pattern=r'^\d{4}-\d{2}-\d{2}$'), zone_ids: str | None = None, authorization: str = Header(default='')):
    user_id = application.user_id(authorization) if authorization else None
    return application.salon.availability(service_id, therapist_id, date, zone_ids.split(',') if zone_ids is not None else None, user_id)


@app.post('/api/v1/quote', tags=['Bookings'])
def quote(payload: QuoteCreate):
    return application.salon.quote(**payload.model_dump())


@app.post('/api/v1/holds', status_code=201, tags=['Bookings'])
def hold(payload: HoldCreate, user_id: int = Depends(authenticated)):
    return application.salon.hold(user_id, **payload.model_dump())


@app.post('/api/v1/holds/{hold_id}/release', tags=['Bookings'])
def release_hold(hold_id: str, user_id: int = Depends(authenticated)):
    return application.salon.release_hold(user_id, hold_id)


@app.post('/api/v1/admin/login', response_model=AuthResponse, tags=['Auth'])
def password_login(payload: PasswordLogin, request: Request):
    return application.auth_password(payload.model_dump(), request.client.host if request.client else '')


@app.get('/api/v1/admin/{path:path}', tags=['Administration'])
@app.post('/api/v1/admin/{path:path}', tags=['Administration'])
async def admin_api(path: str, request: Request, authorization: str = Header(default='')):
    try:
        payload = await request.json() if request.method == 'POST' else None
    except ValueError:
        raise ApiError(422, 'validation_error', 'Nieprawidłowy JSON.')
    try:
        result, status = application.dispatch(request.method, '/admin/' + path, payload, dict(request.query_params), authorization, request.client.host)
    except ValidationError as error:
        raise ApiError(422, 'validation_error', 'Sprawdź dane formularza.', [{'field': '.'.join(map(str, e['loc'])), 'message': e['msg']} for e in error.errors()])
    return JSONResponse(result, status_code=status)


@app.post('/api/v1/bookings', response_model=BookingView, status_code=201, tags=['Bookings'])
def create_booking(payload: BookingCreate, user_id: int = Depends(authenticated)):
    return application.salon.book(user_id, **payload.model_dump())


@app.get('/api/v1/bookings', response_model=list[BookingView], tags=['Bookings'])
def bookings(user_id: int = Depends(authenticated)):
    return application.salon.visits(user_id)


@app.post('/api/v1/bookings/{booking_id}/cancel', response_model=BookingView, tags=['Bookings'])
def cancel(booking_id: str, user_id: int = Depends(authenticated)):
    return application.salon.cancel(user_id, booking_id)


@app.get('/assets/runtime-config.js', include_in_schema=False)
def frontend_config():
    return Response('window.MASSAGE_API_BASE = ' + json.dumps(settings.frontend_api_base) + ';', media_type='application/javascript', headers={'Cache-Control': 'no-store'})


app.mount('/assets', StaticFiles(directory=ROOT / 'frontend' / 'assets'), name='assets')
photos = ROOT / 'data' / 'public' / 'photos'
photos.mkdir(parents=True, exist_ok=True)
app.mount('/photos', StaticFiles(directory=photos), name='photos')


@app.get('/', include_in_schema=False)
def index():
    return FileResponse(ROOT / 'frontend' / 'index.html')


@app.get('/privacy', include_in_schema=False)
def privacy():
    return FileResponse(ROOT / 'frontend' / 'privacy.html')


@app.get('/admin', include_in_schema=False)
def admin_page():
    return FileResponse(ROOT / 'frontend' / 'admin.html')

