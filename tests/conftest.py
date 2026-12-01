import importlib.util
from dataclasses import replace
import pytest
from app.api import Application
from app.config import settings
from app.services import now_local
import datetime as dt


@pytest.fixture
def application(tmp_path):
    cfg = replace(settings, database_url='sqlite:///' + (tmp_path / 'test.db').as_posix(), session_secret='testing-session-secret-1234567890123456789',
        bot_token='123:test-token', app_env='development', allow_demo=True)
    app = Application(cfg)
    yield app
    app.engine.dispose()


@pytest.fixture
def day():
    date = now_local().date() + dt.timedelta(days=1)
    while date.weekday() == 6:
        date += dt.timedelta(days=1)
    return date.isoformat()


@pytest.fixture
def user(application):
    return application.salon.upsert_user('demo:test-user', 'Test User')


@pytest.fixture
def client(application, monkeypatch):
    if importlib.util.find_spec('fastapi'):
        from fastapi.testclient import TestClient
        from app import main
        monkeypatch.setattr(main, 'application', application)
        with TestClient(main.app) as client:
            yield client
    else:
        from app.preview import create_preview
        with create_preview(application).test_client() as client:
            yield client


def json_body(response):
    return response.get_json() if hasattr(response, 'get_json') else response.json()

