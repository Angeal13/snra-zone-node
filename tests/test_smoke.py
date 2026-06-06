# tests/test_smoke.py
"""
SNRA Zone Node — smoke tests.
Run: make test
Or: pytest tests/ -v
"""
import os
import pytest
import requests

BASE = os.environ.get('TEST_BASE_URL', 'http://localhost')


def test_health():
    r = requests.get(f"{BASE}/health", timeout=5)
    assert r.status_code == 200
    data = r.json()
    assert data['status'] == 'ok'
    assert 'zone' in data


def test_login_invalid():
    r = requests.post(f"{BASE}/api/auth/login",
                      json={'username': 'nobody', 'password': 'wrong'})
    assert r.status_code == 401


def test_search_requires_auth():
    r = requests.get(f"{BASE}/api/school/search")
    assert r.status_code == 401


def test_grades_requires_auth():
    r = requests.post(f"{BASE}/api/grades", json={})
    assert r.status_code == 401


def test_transfer_ping():
    r = requests.get(f"{BASE}/api/transfer/ping", timeout=5)
    assert r.status_code == 200
    assert r.json()['status'] == 'ok'


def test_transfer_provide_requires_data():
    r = requests.post(f"{BASE}/api/transfer/provide", json={})
    assert r.status_code in (400, 401)


def test_login_and_search(viewer_token):
    if not viewer_token:
        pytest.skip("TEST_VIEWER_USER / TEST_VIEWER_PASS not set")
    r = requests.get(
        f"{BASE}/api/school/search?national_id=GQ-BIO-2024-000001",
        headers={'Authorization': f'Bearer {viewer_token}'}
    )
    assert r.status_code == 200
    data = r.json()
    assert 'found' in data


def test_report_card_requires_auth():
    r = requests.get(f"{BASE}/api/school/report-card?student_id=1")
    assert r.status_code == 401


@pytest.fixture(scope='session')
def viewer_token():
    username = os.environ.get('TEST_VIEWER_USER')
    password = os.environ.get('TEST_VIEWER_PASS')
    if not username or not password:
        return None
    r = requests.post(f"{BASE}/api/auth/login",
                      json={'username': username, 'password': password})
    return r.json().get('token') if r.status_code == 200 else None
