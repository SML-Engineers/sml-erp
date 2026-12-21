"""The development server must not leak database connections (retest 20-21 Dec 2026)."""

from config.db import connection_max_age


def test_development_server_closes_connections_after_each_request():
    assert connection_max_age(["manage.py", "runserver", "0.0.0.0:8000"], 60) == 0


def test_gunicorn_and_worker_keep_configured_age():
    assert connection_max_age(["gunicorn", "config.wsgi:application"], 60) == 60
    assert connection_max_age(["celery", "-A", "config", "worker"], 60) == 60
    assert connection_max_age(["manage.py", "migrate"], 30) == 30
