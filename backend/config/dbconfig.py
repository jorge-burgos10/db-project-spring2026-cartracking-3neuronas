import os
import threading

from . import env_loader  # noqa: F401 — load .env before reading variables
from psycopg2.pool import ThreadedConnectionPool

PG_DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "database": os.getenv("DB_NAME", "car_tracking"),
    "user": os.getenv("DB_USER", "admin"),
    "password": os.getenv("DB_PASSWORD", ""),
    "port": int(os.getenv("DB_PORT", "5432")),
    "connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "5")),
}

POOL_CONFIG = {
    "minconn": int(os.getenv("DB_POOL_MIN", "1")),
    "maxconn": int(os.getenv("DB_POOL_MAX", "5")),
}

_pool_lock = threading.Lock()
_shared_pool: ThreadedConnectionPool | None = None


def get_pool() -> ThreadedConnectionPool:
    """Return a single shared connection pool per worker process."""
    global _shared_pool
    if _shared_pool is None or _shared_pool.closed:
        with _pool_lock:
            if _shared_pool is None or _shared_pool.closed:
                if not PG_DB_CONFIG["password"]:
                    raise RuntimeError("DB_PASSWORD environment variable is not set")
                _shared_pool = ThreadedConnectionPool(
                    POOL_CONFIG["minconn"],
                    POOL_CONFIG["maxconn"],
                    **PG_DB_CONFIG,
                )
    return _shared_pool


def close_pool() -> None:
    """Close the shared connection pool on application shutdown."""
    global _shared_pool
    with _pool_lock:
        if _shared_pool is not None and not _shared_pool.closed:
            _shared_pool.closeall()
        _shared_pool = None
