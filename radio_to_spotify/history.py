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
    status        TEXT NOT NULL,  -- added | already_in_playlist | not_found | dry_run | no_playlist
    program       TEXT,           -- programa da rádio a que a música pertencia (se houver)
    playlist      TEXT            -- playlist de destino (nome/ID/link, como na configuração)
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
        self._migrate()

    def _columns(self) -> set[str]:
        return {row[1] for row in self._conn.execute("PRAGMA table_info(plays)")}

    def _migrate(self) -> None:
        """Acrescenta as colunas novas a um histórico criado por uma versão anterior."""
        cols = self._columns()
        for col in ("program", "playlist"):
            if col not in cols:
                self._conn.execute(f"ALTER TABLE plays ADD COLUMN {col} TEXT")
        self._conn.commit()

    def last_song_key(self, station: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT song_key FROM plays WHERE station = ? ORDER BY id DESC LIMIT 1",
                (station,),
            ).fetchone()
        return row[0] if row else None

    def record(self, station: str, song: Song, status: str, uri: str | None = None,
               program: str | None = None, playlist: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO plays (played_at, station, artist, title, song_key, detected_by,"
                " spotify_uri, status, program, playlist) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    station, song.artist, song.title, song.key, song.source, uri, status,
                    program, playlist,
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

    def recent_detailed(self, limit: int = 20, station: str | None = None) -> list[dict]:
        """Como recent(), com programa e playlist (vazios num histórico antigo)."""
        with self._lock:
            cols = self._columns()
            program = "program" if "program" in cols else "NULL"
            playlist = "playlist" if "playlist" in cols else "NULL"
            query = (f"SELECT played_at, station, {program}, {playlist}, artist, title, status "
                     "FROM plays")
            params: tuple = ()
            if station:
                query += " WHERE station = ?"
                params = (station,)
            query += " ORDER BY id DESC LIMIT ?"
            rows = self._conn.execute(query, (*params, limit)).fetchall()
        keys = ("played_at", "station", "program", "playlist", "artist", "title", "status")
        return [dict(zip(keys, r)) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
