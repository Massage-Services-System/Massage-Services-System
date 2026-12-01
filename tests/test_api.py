import importlib.util
import pytest
from conftest import json_body


def login(client):
    response = client.post('/api/v1/auth/demo', json={})
    assert response.status_code == 200
    return {'Authorization': 'Bearer ' + json_body(response)['access_token']}


def test_health_catalog_and_static(client):
    assert client.get('/').status_code == 200
    assert client.get('/assets/style.css').status_code == 200
    assert client.get('/assets/app.js').status_code == 200
    assert client.get('/assets/lotus.png').status_code == 200
    assert client.get('/privacy').status_code == 200
    assert json_body(client.get('/api/v1/health'))['status'] == 'ok'
    assert len(json_body(client.get('/api/v1/zones'))) == 24
    assert len(json_body(client.get('/api/v1/massages'))) == 6
    assert client.get('/api/v1/massages?zone=').status_code == 422
    assert client.get('/api/v1/massages?zone=unknown').status_code == 422
    config = json_body(client.get('/api/v1/config'))
    assert 'bot_token' not in str(config) and 'secret' not in str(config)


def test_complete_http_booking_scenario(client, day):
    headers = login(client)
    payload = {'service_id': 1, 'therapist_id': 1, 'date': day, 'time': '10:00'}
    assert '10:00' in json_body(client.get(f'/api/v1/availability?service_id=1&therapist_id=1&date={day}'))['slots']
    result = client.post('/api/v1/bookings', json=payload, headers=headers)
    assert result.status_code == 201
    booking = json_body(result)
    assert len(json_body(client.get('/api/v1/bookings', headers=headers))) == 1
    duplicate = client.post('/api/v1/bookings', json=payload, headers=headers)
    assert duplicate.status_code == 409 and json_body(duplicate)['error']['code'] == 'slot_unavailable'
    other_headers = login(client)
    assert json_body(client.get('/api/v1/bookings', headers=other_headers)) == []
    assert client.post(f"/api/v1/bookings/{booking['id']}/cancel", headers=other_headers, json={}).status_code == 404
    cancel = client.post(f"/api/v1/bookings/{booking['id']}/cancel", headers=headers, json={})
    assert cancel.status_code == 200 and json_body(cancel)['status'] == 'cancelled'
    assert '10:00' in json_body(client.get(f'/api/v1/availability?service_id=1&therapist_id=1&date={day}'))['slots']


@pytest.mark.parametrize('payload', [{}, {'service_id':'1','therapist_id':1,'date':'2027-01-01','time':'10:00'}, {'service_id':1,'therapist_id':1,'date':'bad','time':'bad'}])
def test_validation_format(client, payload):
    response = client.post('/api/v1/bookings', json=payload, headers=login(client))
    assert response.status_code == 422
    assert json_body(response)['error']['code'] == 'validation_error'


def test_path_traversal_and_secret_files_not_served(client):
    for path in ['/assets/../../.env', '/.env', '/app/config.py', '/data/massage.db']:
        assert client.get(path).status_code == 404


@pytest.mark.skipif(not importlib.util.find_spec('fastapi'), reason='FastAPI unavailable in restricted offline environment; run after START.cmd installs dependencies.')
def test_fastapi_openapi_routes(client):
    assert client.get('/docs').status_code == 200
    paths = json_body(client.get('/openapi.json'))['paths']
    for route in ['/health','/config','/auth/telegram','/auth/demo','/me','/zones','/massages','/therapists','/availability','/bookings','/bookings/{booking_id}/cancel']:
        assert '/api/v1' + route in paths

