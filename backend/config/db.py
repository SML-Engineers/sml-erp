"""How long Django keeps a database connection open between requests."""


def connection_max_age(argv: list[str], configured: int) -> int:
    """Seconds to keep a connection open, or 0 to close it after every request.

    Django's development server (``manage.py runserver``) answers every request in a new
    thread. A connection kept open by a finished thread is never closed or reused, so with
    persistent connections each request left one behind until PostgreSQL refused new ones
    ("too many clients already"), after a few hours on the Docker PC stack (retest 20-21
    Dec 2026). The development server therefore always closes its connections; gunicorn
    (test and production servers) and the Celery worker reuse theirs as configured.
    """
    if len(argv) > 1 and argv[1] == "runserver":
        return 0
    return configured
