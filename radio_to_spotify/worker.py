"""O 'ouvinte' de uma rádio: ciclo de deteção e adição à playlist."""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import Station
from .history import History
from .programs import Program, resolve_program
from .recognize import Recognizer
from .spotify_client import SpotifyUnavailable
from .song import Song, parse_stream_title, stream_program_name
from .stream import StreamListener, decode_sample, read_icy_title, record_sample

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
        self.listener: Optional[StreamListener] = None
        self._events: "queue.Queue[str]" = queue.Queue()
        self._process_lock = threading.Lock()
        # Músicas que ficaram por tratar porque o Spotify não respondeu:
        # (música, programa, como foi identificado). Tentadas em cada verificação.
        self._pending: list[tuple[Song, Optional[Program], str]] = []
        self._tz = None
        if station.timezone:
            from zoneinfo import ZoneInfo
            self._tz = ZoneInfo(station.timezone)

    # ---------- ciclo ----------

    def run(self, max_runs: Optional[int] = None, deadline: Optional[float] = None) -> None:
        """Ouve a rádio com uma ligação contínua ao stream.

        Para quando fizer max_runs verificações, quando chegar a deadline
        (time.monotonic()) ou quando o stop_event for ativado. Sem nenhum dos
        limites, corre até ser parado.
        """
        st = self.station
        limits = []
        if max_runs:
            limits.append(f"{max_runs} verificação(ões)")
        if deadline:
            limits.append(f"{(deadline - time.monotonic()) / 60:.0f} min")
        self.log.info("A ouvir %s (%s), verificação a cada %ss%s", st.name, st.source,
                      st.interval_seconds, f"; limite: {', '.join(limits)}" if limits else "")
        self.listener = StreamListener(
            st.stream_url, st.slug,
            buffer_seconds=max(st.sample_seconds * 3, 60),
            preroll_seconds=st.preroll_seconds,
            on_title=self._events.put,
        )
        self.listener.start()
        try:
            self._loop(max_runs, deadline)
        finally:
            self.listener.stop()
            self.listener.join(timeout=10)
            self.log.info("Parado.")

    def _loop(self, max_runs: Optional[int], deadline: Optional[float]) -> None:
        st = self.station
        # Primeira verificação: quando já houver áudio limpo e/ou título, com um limite.
        first_wait = st.preroll_seconds + st.sample_seconds + 30
        next_check = time.monotonic() + first_wait
        runs = 0
        while not self.stop_event.is_set():
            now = time.monotonic()
            if deadline and now >= deadline:
                self.log.info("Fim do tempo definido.")
                return
            if runs == 0 and self._ready():
                next_check = now
            timeout = max(0.0, next_check - now)
            if deadline:
                timeout = min(timeout, max(0.0, deadline - now))
            try:
                raw = self._events.get(timeout=min(timeout, 1.0))
                self._safe(self.on_stream_title, raw)
                continue
            except queue.Empty:
                pass
            if time.monotonic() < next_check:
                continue
            self._safe(self.check)
            runs += 1
            if max_runs and runs >= max_runs:
                self.log.info("Feitas %d verificação(ões).", runs)
                return
            next_check = time.monotonic() + st.interval_seconds

    def _ready(self) -> bool:
        # Conta o que já chegou (título ou áudio limpo), mesmo que a ligação tenha
        # caído entretanto: o leitor volta a ligar sozinho.
        lst = self.listener
        if lst is None:
            return False
        if self.station.source == "metadata":
            return bool(lst.title) or lst.has_icy is False
        return lst.clean_seconds() >= self.station.sample_seconds or (
            self.station.source == "auto" and bool(lst.title)
            and parse_stream_title(lst.title) is not None)

    def _safe(self, fn, *args) -> None:
        try:
            fn(*args)
        except Exception as exc:  # um erro numa verificação não pode parar a rádio
            self.log.warning("Erro (%s).", exc)
            self.log.debug("Detalhe:", exc_info=True)

    def on_stream_title(self, raw: str) -> None:
        """Chamado quando o título no stream muda: as músicas que vêm nos metadados
        são tratadas logo, sem esperar pela verificação seguinte."""
        self.log.debug("Título no stream mudou: %r", raw)
        self._update_stream_program(raw)
        if self.station.source in ("auto", "metadata") and raw:
            song = parse_stream_title(raw)
            if song:
                self.process(song)

    def check(self) -> Optional[Song]:
        """Uma verificação (de interval_seconds em interval_seconds)."""
        self.retry_pending()
        return self.run_once()

    def retry_pending(self) -> None:
        """Volta a tentar as músicas que ficaram pendentes por o Spotify falhar."""
        if not self._pending:
            return
        self.log.info("A tentar outra vez %d música(s) pendente(s) no Spotify.",
                      len(self._pending))
        with self._process_lock:
            for song, program, how in list(self._pending):
                self._pending.remove((song, program, how))
                self.log.info("Pendente: %s", song)
                if self.handle_song(song, resolved=(program, how)) == "error":
                    break  # o Spotify continua em baixo: as restantes ficam para depois

    MAX_PENDING = 100

    def run_forever(self) -> None:
        self.run()

    def run_once(self) -> Song | None:
        self.log.debug("--- Verificação (%s, source=%s)", self.station.stream_url,
                       self.station.source)
        song = self.detect()
        if song is None:
            self.log.debug("Nenhuma música detetada nesta verificação.")
            return None
        return self.process(song)

    def process(self, song: Song) -> Song | None:
        with self._process_lock:
            return self._process(song)

    def _process(self, song: Song) -> Song | None:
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
        if self.listener is not None:
            raw = self.listener.title  # já lido pela ligação contínua
            self.log.debug("Título no stream (StreamTitle): %r", raw)
            self._update_stream_program(raw)
        elif self._needs_stream_title():
            raw = read_icy_title(self.station.stream_url,
                                 wait_seconds=self.station.preroll_seconds)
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
        st = self.station
        lst = self.listener
        if lst is not None and lst.bufferable:
            if lst.in_ad():
                self.log.debug("Publicidade a passar (preroll ou marcada no stream): "
                               "sem reconhecimento nesta verificação.")
                return None
            data = lst.snapshot(st.sample_seconds)
            if data is None:
                self.log.debug("Ainda não há %ss de áudio limpo na ligação contínua.",
                               st.sample_seconds)
                return None
            self.log.debug("A reconhecer os últimos %ss da ligação contínua com %s...",
                           st.sample_seconds, self.recognizer.name)
            sample = decode_sample(data, lst.extension, st.sample_seconds, self.workdir)
        else:
            # Formatos que não se podem guardar aos bocados (ex.: Ogg, HLS): grava à parte.
            self.log.debug("A gravar %ss do stream para reconhecer com %s...",
                           st.sample_seconds, self.recognizer.name)
            sample = record_sample(st.stream_url, st.sample_seconds, self.workdir,
                                   skip_seconds=st.preroll_seconds)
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

    def handle_song(self, song: Song,
                    resolved: Optional[tuple[Optional[Program], str]] = None) -> str:
        """Devolve o estado final (o da última playlist, se houver várias).

        resolved: programa já identificado (ao tentar de novo uma música pendente,
        conta o programa da altura em que foi detetada, não o atual)."""
        program, how = resolved if resolved is not None else self.current_program()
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
        try:
            return self._to_spotify(song, targets, pname)
        except SpotifyUnavailable as exc:
            self.log.warning("  Não adicionada (por agora): %s ao tratar %s. Fica pendente; "
                             "nova tentativa na próxima verificação.", exc, song)
            for pl in targets:
                self.history.record(self.station.name, song, "error", program=pname,
                                    playlist=pl)
            if not any(s.key == song.key for s, _, _ in self._pending):
                self._pending.append((song, program, how))
                if len(self._pending) > self.MAX_PENDING:
                    dropped = self._pending.pop(0)
                    self.log.warning("Demasiadas músicas pendentes: %s foi descartada.",
                                     dropped[0])
            return "error"

    def _to_spotify(self, song: Song, targets: list[str], pname: Optional[str]) -> str:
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
