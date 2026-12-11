"""One Postgres database per pytest-xdist worker, named with the run id."""

import os
import subprocess
import sys
import warnings
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from app.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
WORKER = os.environ.get("PYTEST_XDIST_WORKER")
MAX_DB_NAME_BYTES = 63
# set at the bottom when this process is an xdist worker
worker_url: URL | None = None


def _recreate(url: URL, create: bool) -> None:
    """Drop the database, then create it again if `create` is true."""
    engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        name = connection.dialect.identifier_preparer.quote(str(url.database))
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        if create:
            connection.execute(text(f"CREATE DATABASE {name}"))
    engine.dispose()


def _setup(worker: str) -> URL:
    """Create and migrate this worker's database and point DATABASE_URL at it."""
    if "app.db" in sys.modules:
        raise RuntimeError("import worker_db before any app.db import")
    run_id = os.environ.get("PYTEST_XDIST_TESTRUNUID")
    if not run_id:
        raise RuntimeError("PYTEST_XDIST_TESTRUNUID is not set (needs pytest-xdist >= 3.8)")
    base = make_url(get_settings().database_url)
    # the run id keeps two runs on one DATABASE_URL from dropping each other's databases
    name = f"{base.database}_{run_id[:12]}_{worker}"
    # Postgres silently truncates longer names, so two runs could end up sharing one
    if len(name.encode()) > MAX_DB_NAME_BYTES:
        raise RuntimeError(f"worker database name is over {MAX_DB_NAME_BYTES} bytes: {name}")
    url = base.set(database=name)
    _recreate(url, create=True)
    try:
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
    except BaseException:
        try:
            _recreate(url, create=False)
        except Exception as error:
            warnings.warn(f"could not drop {url.database}: {error}", stacklevel=2)
        raise
    return url


def drop() -> None:
    """Drop this worker's database; does nothing outside an xdist worker."""
    if worker_url is not None:
        _recreate(worker_url, create=False)


if WORKER is not None:
    worker_url = _setup(WORKER)
