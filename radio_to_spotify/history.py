"""Histórico em SQLite: o que tocou, o que foi adicionado, e evitar repetições."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .song import Song

SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    played_at     TEXT NOT NULL,
    station       TEXT NOT NULL,
    artist        TEXT NOT NULL,
    title         TEXT NOT NULL,
    song_key      TEXT NOT NULL,
    detected_by   TEXT NOT NULL,
    spotify_uri   TEXT,
    status        TEXT NOT NULL   -- added | already_in_playlist | not_found | dry_run | error
);
CREATE INDEX IF NOT EXISTS idx_plays_station ON plays(station, played_at);
"""


class History:
    def __init__(self, path: Path, readonly: bool = False):
        self._lock = threading.Lock()
        if readonly:
            # Só leitura: permite consultar o histórico de um serviço que corre com
            # outro utilizador (instalação de sistema), sem precisar de escrever.
            if not path.exists():
                self._conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._conn.executescript(SCHEMA)
            else:
                self._conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro",
                                             uri=True, check_same_thread=False)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(SCHEMA)

    def last_song_key(self, station: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT song_key FROM plays WHERE station = ? ORDER BY id DESC LIMIT 1",
                (station,),
            ).fetchone()
        return row[0] if row else None

    def record(self, station: str, song: Song, status: str, uri: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO plays (played_at, station, artist, title, song_key, detected_by,"
                " spotify_uri, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    station, song.artist, song.title, song.key, song.source, uri, status,
                ),
            )
            self._conn.commit()

    def recent(self, limit: int = 20, station: str | None = None) -> list[tuple]:
        query = "SELECT played_at, station, artist, title, status FROM plays"
        params: tuple = ()
        if station:
            query += " WHERE station = ?"
            params = (station,)
        query += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            return self._conn.execute(query, (*params, limit)).fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
