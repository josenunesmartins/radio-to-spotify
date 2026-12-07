"""Ligação ao stream da rádio: ler o título (ICY) e gravar excertos de áudio."""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

import requests

from .song import fix_mojibake

log = logging.getLogger("radio2spotify.stream")

USER_AGENT = "radio-to-spotify/1.0 (+https://github.com/)"


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_icy_title(url: str, timeout: float = 15.0, wait_seconds: float = 0) -> str | None:
    """Lê o 'StreamTitle' que muitas rádios Icecast/Shoutcast enviam no stream.

    Devolve None se a rádio não enviar metadados ICY, e "" se os envia mas o
    título está vazio (publicidade, locução, intervalo). Com wait_seconds > 0,
    continua a ler até chegar um título não vazio ou passar esse tempo (útil em
    rádios que põem publicidade no início de cada ligação).
    """
    headers = {"Icy-MetaData": "1", "User-Agent": USER_AGENT}
    with requests.get(url, headers=headers, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        metaint = resp.headers.get("icy-metaint")
        icy_name = resp.headers.get("icy-name")
        if icy_name:
            icy_name = fix_mojibake(icy_name)  # os cabeçalhos HTTP chegam lidos como Latin-1
        log.debug("Stream: %s %s, icy-name=%r, icy-metaint=%r", resp.status_code,
                  resp.headers.get("content-type"), icy_name, metaint)
        if not metaint:
            log.debug("A rádio não envia metadados ICY (sem cabeçalho icy-metaint).")
            return None
        metaint = int(metaint)
        raw = resp.raw
        until = time.monotonic() + wait_seconds
        while True:
            raw.read(metaint)  # salta o bloco de áudio
            length_byte = raw.read(1)
            if not length_byte:
                return ""
            length = length_byte[0] * 16
            if length:
                meta = _decode(raw.read(length).rstrip(b"\x00"))
                log.debug("Metadados ICY recebidos: %r", meta)
                title = parse_icy_metadata(meta) or ""
                if title or time.monotonic() >= until:
                    return title
            elif time.monotonic() >= until:
                log.debug("Bloco de metadados ICY vazio (a rádio não enviou título).")
                return ""


def parse_icy_metadata(meta: str) -> str | None:
    """Extrai o valor de StreamTitle='...'; de um bloco de metadados ICY."""
    marker = "StreamTitle='"
    start = meta.find(marker)
    if start == -1:
        return None
    start += len(marker)
    end = meta.find("';", start)
    if end == -1:
        end = meta.rfind("'")
    title = meta[start:end].strip() if end > start else ""
    return title or None


_ICY_FIELD = re.compile(r"(\w+)='(.*?)';", re.DOTALL)


def parse_icy_fields(meta: str) -> dict[str, str]:
    """Todos os campos de um bloco ICY (StreamTitle, StreamUrl, adw_ad, ...)."""
    return {k: v for k, v in _ICY_FIELD.findall(meta)}


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def record_sample(url: str, seconds: int, workdir: Path | None = None,
                  skip_seconds: int = 0) -> Path:
    """Grava `seconds` segundos do stream para um ficheiro WAV mono 16 kHz,
    depois de deitar fora os primeiros `skip_seconds` (publicidade da ligação).
    Usado quando o áudio não pode vir da ligação contínua (ex.: HLS, Ogg)."""
    if not ffmpeg_available():
        raise RuntimeError("O ffmpeg não está instalado (é preciso para o modo 'audio').")
    workdir = workdir or Path(tempfile.gettempdir())
    workdir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="r2s-", suffix=".wav", dir=workdir)
    os.close(fd)
    out = Path(name)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-user_agent", USER_AGENT,
        "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
        "-i", url,
        *(["-ss", str(skip_seconds)] if skip_seconds else []),
        "-t", str(seconds),
        "-vn", "-ac", "1", "-ar", "16000",
        str(out),
    ]
    log.debug("A gravar excerto: %s", " ".join(cmd))
    try:
        subprocess.run(cmd, check=True, timeout=seconds + skip_seconds + 45,
                       capture_output=True)
    except subprocess.CalledProcessError as exc:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg falhou: {exc.stderr.decode(errors='replace').strip()}") from exc
    except subprocess.TimeoutExpired as exc:
        out.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg demorou demasiado a gravar o excerto") from exc
    if not out.exists() or out.stat().st_size < 1000:
        out.unlink(missing_ok=True)
        raise RuntimeError("O excerto gravado está vazio")
    return out


# ---------------------------------------------------------------- ligação contínua

# Formatos que se podem cortar a meio e voltar a juntar (o ffmpeg ressincroniza).
_BUFFERABLE = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/aac": ".aac",
               "audio/aacp": ".aac", "audio/x-aac": ".aac"}


def decode_sample(data: bytes, ext: str, seconds: int, workdir: Path | None = None) -> Path:
    """Converte áudio guardado (MP3/AAC) num WAV mono 16 kHz para o reconhecimento."""
    if not ffmpeg_available():
        raise RuntimeError("O ffmpeg não está instalado (é preciso para o modo 'audio').")
    workdir = workdir or Path(tempfile.gettempdir())
    workdir.mkdir(parents=True, exist_ok=True)
    fd, src = tempfile.mkstemp(prefix="r2s-", suffix=ext, dir=workdir)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    fd, name = tempfile.mkstemp(prefix="r2s-", suffix=".wav", dir=workdir)
    os.close(fd)
    out = Path(name)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-t", str(seconds), "-vn", "-ac", "1", "-ar", "16000", str(out)]
    try:
        subprocess.run(cmd, check=True, timeout=60, capture_output=True)
    except subprocess.CalledProcessError as exc:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg falhou: {exc.stderr.decode(errors='replace').strip()}") from exc
    finally:
        Path(src).unlink(missing_ok=True)
    if out.stat().st_size < 1000:
        out.unlink(missing_ok=True)
        raise RuntimeError("O excerto de áudio está vazio")
    return out


class StreamListener(threading.Thread):
    """Mantém uma ligação aberta ao stream de uma rádio.

    - Lê os metadados ICY à medida que chegam e chama on_title(título) quando mudam.
    - Guarda os últimos segundos de áudio (MP3/AAC), para o reconhecimento não ter
      de abrir uma ligação nova (e ouvir outra vez a publicidade do início).
    - Ignora o áudio dos primeiros preroll_seconds de cada ligação e o que a rádio
      marca como publicidade nos metadados (adw_ad='true' + durationMilliseconds).
    - Se a ligação cair, volta a ligar, com esperas crescentes.
    """

    def __init__(self, url: str, name: str, buffer_seconds: float = 60,
                 preroll_seconds: float = 0,
                 on_title: Optional[Callable[[str], None]] = None,
                 read_timeout: float = 30, max_backoff: float = 300):
        super().__init__(name=f"{name}-stream", daemon=True)
        self.url = url
        self.buffer_seconds = buffer_seconds
        self.preroll_seconds = preroll_seconds
        self.on_title = on_title
        self.read_timeout = read_timeout
        self.max_backoff = max_backoff
        self.log = logging.getLogger(f"radio2spotify.{name}")
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._resp = None
        # Estado da ligação atual
        self.connected = threading.Event()
        self.connections = 0
        self.has_icy: Optional[bool] = None
        self.content_type = ""
        self.bitrate_kbps: Optional[int] = None
        self.title: Optional[str] = None       # último StreamTitle (pode ser "")
        self._chunks: deque[tuple[float, bytes]] = deque()  # (tempo no stream, dados)
        self._stream_t = 0.0                    # segundos de áudio recebidos nesta ligação
        self._ad_until = 0.0                    # publicidade marcada até este tempo
        self._t0 = 0.0

    # ---------- controlo ----------

    def stop(self) -> None:
        self._stopping.set()
        resp = self._resp
        if resp is not None:
            try:
                resp.close()  # desbloqueia a leitura
            except Exception:
                pass

    @property
    def bufferable(self) -> bool:
        return self.content_type in _BUFFERABLE

    @property
    def extension(self) -> str:
        return _BUFFERABLE.get(self.content_type, ".bin")

    def clean_seconds(self) -> float:
        """Segundos de áudio aproveitável (depois do preroll e da publicidade)."""
        with self._lock:
            start = max(self.preroll_seconds, self._ad_until)
            return max(0.0, self._stream_t - start)

    def in_ad(self) -> bool:
        with self._lock:
            return self._stream_t < max(self.preroll_seconds, self._ad_until)

    def snapshot(self, seconds: float) -> Optional[bytes]:
        """Os últimos `seconds` de áudio limpo, ou None se ainda não houver."""
        with self._lock:
            start = max(self.preroll_seconds, self._ad_until, self._stream_t - seconds)
            if self._stream_t - start < seconds * 0.8:
                return None
            data = b"".join(d for t, d in self._chunks if t > start)
        return data or None

    # ---------- leitura ----------

    def run(self) -> None:
        backoff = 5.0
        while not self._stopping.is_set():
            try:
                self._connect_and_read()
                backoff = 5.0
            except Exception as exc:
                if self._stopping.is_set():
                    break
                self.log.warning("Ligação ao stream perdida (%s). Nova ligação em %.0fs.",
                                 exc, backoff)
                self.log.debug("Detalhe:", exc_info=True)
            finally:
                self.connected.clear()
                self._resp = None
            if self._stopping.wait(backoff):
                break
            backoff = min(backoff * 2, self.max_backoff)

    def _reset(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._stream_t = 0.0
            self._ad_until = 0.0
        self._t0 = time.monotonic()

    def _add_audio(self, data: bytes) -> None:
        with self._lock:
            if self.bitrate_kbps:
                self._stream_t += len(data) * 8 / (self.bitrate_kbps * 1000)
            else:
                self._stream_t = time.monotonic() - self._t0
            self._chunks.append((self._stream_t, data))
            limit = self._stream_t - self.buffer_seconds
            while self._chunks and self._chunks[0][0] < limit:
                self._chunks.popleft()

    def _handle_meta(self, meta: str) -> None:
        fields = parse_icy_fields(meta)
        if fields.get("adw_ad", "").lower() == "true":
            try:
                ms = int(fields.get("durationMilliseconds", "0"))
            except ValueError:
                ms = 0
            with self._lock:
                self._ad_until = max(self._ad_until, self._stream_t + ms / 1000 + 1)
            self.log.debug("Publicidade marcada no stream (%.0fs): o áudio é ignorado.",
                           ms / 1000)
        title = parse_icy_metadata(meta) or ""
        if title != self.title:
            self.log.debug("Metadados ICY recebidos: %r", meta)
            self.title = title
            if self.on_title:
                self.on_title(title)

    def _connect_and_read(self) -> None:
        headers = {"Icy-MetaData": "1", "User-Agent": USER_AGENT}
        resp = requests.get(self.url, headers=headers, stream=True, timeout=self.read_timeout)
        self._resp = resp
        try:
            resp.raise_for_status()
            self.connections += 1
            self._reset()
            self.content_type = (resp.headers.get("content-type") or "").split(";")[0].strip()
            br = (resp.headers.get("icy-br") or "").split(",")[0].strip()
            self.bitrate_kbps = int(br) if br.isdigit() and int(br) > 0 else None
            metaint = resp.headers.get("icy-metaint")
            self.has_icy = bool(metaint)
            icy_name = fix_mojibake(resp.headers.get("icy-name") or "")
            self.log.info("Ligado ao stream (%s, %s kbps%s)%s.", self.content_type or "?",
                          self.bitrate_kbps or "?", ", com metadados" if metaint else "",
                          f": {icy_name}" if icy_name else "")
            if self.preroll_seconds:
                self.log.debug("Os primeiros %ss de áudio são ignorados (preroll_seconds).",
                               self.preroll_seconds)
            if not metaint:
                self.title = None
            self.connected.set()
            raw = resp.raw
            if metaint:
                metaint = int(metaint)
                while not self._stopping.is_set():
                    data = raw.read(metaint)
                    if len(data) < metaint:
                        raise ConnectionError("o servidor fechou a ligação")
                    self._add_audio(data)
                    length_byte = raw.read(1)
                    if not length_byte:
                        raise ConnectionError("o servidor fechou a ligação")
                    length = length_byte[0] * 16
                    if length:
                        self._handle_meta(_decode(raw.read(length).rstrip(b"\x00")))
            else:
                while not self._stopping.is_set():
                    data = raw.read(8192)
                    if not data:
                        raise ConnectionError("o servidor fechou a ligação")
                    self._add_audio(data)
        finally:
            resp.close()
