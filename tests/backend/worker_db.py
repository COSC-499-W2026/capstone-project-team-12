"""One Postgres database per pytest-xdist worker."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from app.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
WORKER = os.environ.get("PYTEST_XDIST_WORKER")
worker_url: URL | None = None


def _recreate(url: URL, create: bool) -> None:
    engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        name = connection.dialect.identifier_preparer.quote(str(url.database))
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        if create:
            connection.execute(text(f"CREATE DATABASE {name}"))
    engine.dispose()


def _setup(worker: str) -> URL:
    assert "app.db" not in sys.modules, "import worker_db before any app.db import"
    base = make_url(get_settings().database_url)
    url = base.set(database=f"{base.database}_{worker}")
    _recreate(url, create=True)
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    get_settings.cache_clear()
    # own process: alembic's logging config would disable loggers the tests read
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"alembic upgrade head failed on {url.database}:\n{result.stderr}")
    return url


def drop() -> None:
    if worker_url is not None:
        _recreate(worker_url, create=False)


if WORKER is not None:
    worker_url = _setup(WORKER)
