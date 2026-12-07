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
        self.log.debug("--- Verificação (%s, source=%s)", self.station.stream_url,
                       self.station.source)
        song = self.detect()
        if song is None:
            self.log.debug("Nenhuma música detetada nesta verificação.")
            return None
        self.log.debug("Detetado: artista=%r, título=%r (via %s)", song.artist, song.title,
                       song.source)
        pattern = self._ignored_by(song)
        if pattern:
            self.log.debug("Não adicionada: %s — ignorado pelo padrão %r (não é música).",
                           song, pattern)
            return None
        if self.history.last_song_key(self.station.name) == song.key:
            self.log.debug("Não adicionada: %s — é a mesma música da verificação anterior.",
                           song)
            return None
        self.log.info("A tocar: %s  [%s]", song, song.source)
        self.handle_song(song)
        return song

    # ---------- deteção ----------

    def detect(self) -> Song | None:
        source = self.station.source
        if source in ("auto", "metadata"):
            raw = read_icy_title(self.station.stream_url)
            self.log.debug("Título no stream (StreamTitle): %r", raw)
            if raw:
                song = parse_stream_title(raw)
                if song:
                    return song
                self.log.debug("O título do stream não tem o formato 'Artista - Título'.")
                self._last_raw_title = raw
                # Título que não é "Artista - Título" (ex.: nome do programa):
                # em modo auto, tenta-se reconhecer o áudio.
            if source == "metadata":
                self.log.debug("source=metadata: sem título utilizável, não se reconhece áudio.")
                return None
        return self._recognize_audio()

    def _recognize_audio(self) -> Song | None:
        if self.recognizer is None:
            self.log.debug("Reconhecimento de áudio indisponível (sem ffmpeg ou sem Shazam/AudD).")
            return None
        self.log.debug("A gravar %ss do stream para reconhecer com %s...",
                       self.station.sample_seconds, self.recognizer.name)
        sample = record_sample(self.station.stream_url, self.station.sample_seconds, self.workdir)
        try:
            song = self.recognizer.recognize(sample)
        finally:
            sample.unlink(missing_ok=True)
        self.log.debug("Resultado do %s: %s", self.recognizer.name, song or "nada reconhecido")
        return song

    def _ignored_by(self, song: Song) -> str | None:
        """Devolve o padrão de ignore_patterns que corresponde, ou None."""
        text = str(song)
        for p in self._ignore:
            if p.search(text) or p.search(song.artist) or p.search(song.title):
                return p.pattern
        return None

    def _is_ignored(self, song: Song) -> bool:
        return self._ignored_by(song) is not None

    # ---------- Spotify ----------

    def handle_song(self, song: Song) -> str:
        playlist = self.station.playlist
        if self.spotify is None:
            self.log.info("  Não adicionada: modo --no-spotify (só regista o que toca).")
            self.history.record(self.station.name, song, "dry_run")
            return "dry_run"
        match = self.spotify.find_track(song, self.station.min_match_score)
        if match is None:
            best = getattr(self.spotify, "last_best", None)
            if best is None:
                reason = "a pesquisa no Spotify não devolveu resultados"
            else:
                reason = (f"o resultado mais parecido foi {best} com semelhança "
                          f"{best.score:.2f}, abaixo do mínimo {self.station.min_match_score:.2f} "
                          "(min_match_score)")
            self.log.info("  Não adicionada: %s.", reason)
            self.history.record(self.station.name, song, "not_found")
            return "not_found"
        self.log.debug("Encontrada no Spotify: %s (%s, semelhança %.2f)", match, match.uri,
                       match.score)
        if self.dry_run:
            self.log.info("  Não adicionada: modo --dry-run. Seria adicionada a %r: %s (%s)",
                          playlist, match, match.uri)
            self.history.record(self.station.name, song, "dry_run", match.uri)
            return "dry_run"
        playlist_id = self._get_playlist_id()
        if self.station.skip_if_in_playlist and match.uri in self.spotify.playlist_uris(playlist_id):
            self.log.info("  Não adicionada: %s já está na playlist %r.", match, playlist)
            self.history.record(self.station.name, song, "already_in_playlist", match.uri)
            return "already_in_playlist"
        self.spotify.add_track(playlist_id, match.uri)
        self.log.info("  Adicionada à playlist %r: %s", playlist, match)
        self.log.debug("Playlist id %s, faixa %s", playlist_id, match.uri)
        self.history.record(self.station.name, song, "added", match.uri)
        return "added"

    def _get_playlist_id(self) -> str:
        if self._playlist_id is None:
            self._playlist_id = self.spotify.resolve_playlist(self.station.playlist)
        return self._playlist_id
