"""O 'ouvinte' de uma rádio: ciclo de deteção e adição à playlist."""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import Station
from .history import History
from .programs import Program, resolve_program
from .recognize import Recognizer
from .song import Song, parse_stream_title, stream_program_name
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
        self._playlist_ids: dict[str, str] = {}
        # Último nome de programa enviado no stream (mantém-se durante a publicidade
        # e as músicas, até a rádio enviar outro).
        self.stream_program: Optional[str] = None
        self._tz = None
        if station.timezone:
            from zoneinfo import ZoneInfo
            self._tz = ZoneInfo(station.timezone)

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

    def _needs_stream_title(self) -> bool:
        return self.station.source in ("auto", "metadata") or any(
            p.match for p in self.station.programs)

    def _update_stream_program(self, raw: Optional[str]) -> None:
        name = stream_program_name(raw)
        if name and name != self.stream_program:
            self.log.debug("Programa no stream: %r (antes: %r)", name, self.stream_program)
            self.stream_program = name

    def detect(self) -> Song | None:
        source = self.station.source
        raw = None
        if self._needs_stream_title():
            raw = read_icy_title(self.station.stream_url)
            self.log.debug("Título no stream (StreamTitle): %r", raw)
            self._update_stream_program(raw)
        if source in ("auto", "metadata"):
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

    # ---------- programa e playlists de destino ----------

    def now(self) -> datetime:
        return datetime.now(self._tz) if self._tz else datetime.now()

    def current_program(self) -> tuple[Optional[Program], str]:
        return resolve_program(self.station.programs, self.now(), self.stream_program)

    def targets(self, program: Optional[Program]) -> list[str]:
        """Playlists para onde vai a música (pode ser nenhuma)."""
        default = self.station.playlist
        if program is None:
            return [default] if default else []
        out = [program.playlist]
        if program.also_default and default and default != program.playlist:
            out.append(default)
        return out

    # ---------- Spotify ----------

    def handle_song(self, song: Song) -> str:
        """Devolve o estado final (o da última playlist, se houver várias)."""
        program, how = self.current_program()
        pname = program.name if program else None
        if self.station.programs:
            if program:
                self.log.debug("Programa: %r (identificado por %s)", program.name, how)
            else:
                self.log.debug("Nenhum programa da configuração corresponde (no stream: %r).",
                               self.stream_program)
        targets = self.targets(program)
        if not targets:
            self.log.info("  Não adicionada: nenhum programa corresponde (no stream: %r) e a "
                          "rádio não tem playlist por omissão.", self.stream_program)
            self.history.record(self.station.name, song, "no_playlist",
                                program=self.stream_program)
            return "no_playlist"

        if self.spotify is None:
            self.log.info("  Não adicionada: modo --no-spotify (só regista o que toca).")
            for pl in targets:
                self.history.record(self.station.name, song, "dry_run", program=pname, playlist=pl)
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
            for pl in targets:
                self.history.record(self.station.name, song, "not_found",
                                    program=pname, playlist=pl)
            return "not_found"
        self.log.debug("Encontrada no Spotify: %s (%s, semelhança %.2f)", match, match.uri,
                       match.score)

        status = ""
        for playlist in targets:
            status = self._add_to(song, match, playlist, pname)
        return status

    def _add_to(self, song: Song, match, playlist: str, program: Optional[str]) -> str:
        where = f"{playlist!r}" + (f" (programa {program!r})" if program else "")
        if self.dry_run:
            self.log.info("  Não adicionada: modo --dry-run. Seria adicionada a %s: %s (%s)",
                          where, match, match.uri)
            self.history.record(self.station.name, song, "dry_run", match.uri, program, playlist)
            return "dry_run"
        playlist_id = self._get_playlist_id(playlist)
        if self.station.skip_if_in_playlist and match.uri in self.spotify.playlist_uris(playlist_id):
            self.log.info("  Não adicionada: %s já está na playlist %s.", match, where)
            self.history.record(self.station.name, song, "already_in_playlist", match.uri,
                                program, playlist)
            return "already_in_playlist"
        self.spotify.add_track(playlist_id, match.uri)
        self.log.info("  Adicionada à playlist %s: %s", where, match)
        self.log.debug("Playlist id %s, faixa %s", playlist_id, match.uri)
        self.history.record(self.station.name, song, "added", match.uri, program, playlist)
        return "added"

    def _get_playlist_id(self, playlist: str) -> str:
        if playlist not in self._playlist_ids:
            self._playlist_ids[playlist] = self.spotify.resolve_playlist(playlist)
        return self._playlist_ids[playlist]
