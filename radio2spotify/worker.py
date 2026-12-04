"""O 'ouvinte' de uma rádio: ciclo de deteção e adição à playlist."""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

from .config import Station
from .history import History
from .recognize import Recognizer
from .song import Song, parse_stream_title
from .stream import read_icy_title, record_sample

log = logging.getLogger(__name__)


class StationWorker:
    def __init__(
        self,
        station: Station,
        history: History,
        spotify,  # SpotifyPlaylists ou None em dry-run sem Spotify
        recognizer: Recognizer | None,
        stop_event: threading.Event,
        dry_run: bool = False,
        workdir: Path | None = None,
    ):
        self.station = station
        self.history = history
        self.spotify = spotify
        self.recognizer = recognizer
        self.stop_event = stop_event
        self.dry_run = dry_run
        self.workdir = workdir
        self.log = logging.getLogger(f"radio2spotify.{station.slug}")
        self._ignore = [re.compile(p, re.IGNORECASE) for p in station.ignore_patterns]
        self._last_raw_title: str | None = None
        self._playlist_id: str | None = None

    # ---------- ciclo ----------

    def run_forever(self) -> None:
        self.log.info("A ouvir %s (%s), a cada %ss", self.station.name,
                      self.station.source, self.station.interval_seconds)
        failures = 0
        while not self.stop_event.is_set():
            try:
                self.run_once()
                failures = 0
                wait = self.station.interval_seconds
            except Exception as exc:  # um erro numa rádio não pode parar as outras
                failures += 1
                wait = min(self.station.interval_seconds * (2 ** min(failures, 4)), 1800)
                self.log.warning("Erro (%s). Nova tentativa em %ss.", exc, wait)
                self.log.debug("Detalhe:", exc_info=True)
            self.stop_event.wait(wait)
        self.log.info("Parado.")

    def run_once(self) -> Song | None:
        song = self.detect()
        if song is None:
            return None
        if self._is_ignored(song):
            self.log.debug("Ignorado (não é música): %s", song)
            return None
        if self.history.last_song_key(self.station.name) == song.key:
            self.log.debug("Ainda a mesma música: %s", song)
            return None
        self.log.info("A tocar: %s  [%s]", song, song.source)
        self.handle_song(song)
        return song

    # ---------- deteção ----------

    def detect(self) -> Song | None:
        source = self.station.source
        if source in ("auto", "metadata"):
            raw = read_icy_title(self.station.stream_url)
            if raw:
                song = parse_stream_title(raw)
                if song:
                    return song
                if raw != self._last_raw_title:
                    self.log.debug("Título do stream sem formato 'Artista - Título': %r", raw)
                self._last_raw_title = raw
                # Título que não é "Artista - Título" (ex.: nome do programa):
                # em modo auto, tenta-se reconhecer o áudio.
            if source == "metadata":
                return None
        return self._recognize_audio()

    def _recognize_audio(self) -> Song | None:
        if self.recognizer is None:
            return None
        sample = record_sample(self.station.stream_url, self.station.sample_seconds, self.workdir)
        try:
            return self.recognizer.recognize(sample)
        finally:
            sample.unlink(missing_ok=True)

    def _is_ignored(self, song: Song) -> bool:
        text = str(song)
        return any(p.search(text) or p.search(song.artist) or p.search(song.title)
                   for p in self._ignore)

    # ---------- Spotify ----------

    def handle_song(self, song: Song) -> str:
        if self.spotify is None:
            self.history.record(self.station.name, song, "dry_run")
            return "dry_run"
        match = self.spotify.find_track(song, self.station.min_match_score)
        if match is None:
            self.log.info("  Não encontrada no Spotify.")
            self.history.record(self.station.name, song, "not_found")
            return "not_found"
        if self.dry_run:
            self.log.info("  [dry-run] Seria adicionada: %s (%s)", match, match.uri)
            self.history.record(self.station.name, song, "dry_run", match.uri)
            return "dry_run"
        playlist_id = self._get_playlist_id()
        if self.station.skip_if_in_playlist and match.uri in self.spotify.playlist_uris(playlist_id):
            self.log.info("  Já estava na playlist: %s", match)
            self.history.record(self.station.name, song, "already_in_playlist", match.uri)
            return "already_in_playlist"
        self.spotify.add_track(playlist_id, match.uri)
        self.log.info("  Adicionada à playlist: %s", match)
        self.history.record(self.station.name, song, "added", match.uri)
        return "added"

    def _get_playlist_id(self) -> str:
        if self._playlist_id is None:
            self._playlist_id = self.spotify.resolve_playlist(self.station.playlist)
        return self._playlist_id
