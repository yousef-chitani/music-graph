import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache.db")
USER_AGENT = "MusicGraphExplorer/0.1 ( https://github.com/local/music-graph-explorer )"

_mb_lock = threading.Lock()
_last_mb_request = 0.0
MB_MIN_INTERVAL = 1.1  # MusicBrainz policy: max 1 req/sec


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS http_cache (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            created_at REAL NOT NULL,
            ttl REAL NOT NULL
        )
        """
    )
    return conn


def cache_get(key: str) -> Optional[Any]:
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT value, created_at, ttl FROM http_cache WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return None
        value, created_at, ttl = row
        if time.time() - created_at > ttl:
            conn.execute("DELETE FROM http_cache WHERE key = ?", (key,))
            conn.commit()
            return None
        return json.loads(value)
    finally:
        conn.close()


def cache_set(key: str, value: Any, ttl: float = 86400 * 14) -> None:
    conn = _get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO http_cache (key, value, created_at, ttl) VALUES (?, ?, ?, ?)",
            (key, json.dumps(value), time.time(), ttl),
        )
        conn.commit()
    finally:
        conn.close()


def cache_stats() -> dict:
    if not os.path.exists(DB_PATH):
        return {"entries": 0, "size_kb": 0.0}
    conn = _get_conn()
    try:
        count = conn.execute("SELECT COUNT(*) FROM http_cache").fetchone()[0]
    finally:
        conn.close()
    size_kb = round(os.path.getsize(DB_PATH) / 1024.0, 1)
    return {"entries": count, "size_kb": size_kb}


def fetch_json(
    url: str,
    *,
    is_musicbrainz: bool = False,
    ttl: float = 86400 * 14,
    timeout: float = 15.0,
) -> Any:
    cached = cache_get(url)
    if cached is not None:
        return cached

    last_err: Optional[Exception] = None
    for attempt in range(3):
        if is_musicbrainz:
            global _last_mb_request
            with _mb_lock:
                now = time.time()
                wait = MB_MIN_INTERVAL - (now - _last_mb_request)
                if wait > 0:
                    time.sleep(wait)
                _last_mb_request = time.time()

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cache_set(url, data, ttl=ttl)
            return data
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 503) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except Exception as e:
            last_err = e
            if attempt < 2:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise
    raise last_err  # type: ignore[misc]
