"""Ligação ao stream da rádio: ler o título (ICY) e gravar excertos de áudio."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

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


def read_icy_title(url: str, timeout: float = 15.0) -> str | None:
    """Lê o 'StreamTitle' que muitas rádios Icecast/Shoutcast enviam no stream.

    Devolve None se a rádio não enviar metadados ICY, e "" se os envia mas o
    título está vazio neste momento (publicidade, locução, intervalo).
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
        raw.read(metaint)  # salta o bloco de áudio
        length_byte = raw.read(1)
        if not length_byte:
            return ""
        length = length_byte[0] * 16
        if length == 0:
            log.debug("Bloco de metadados ICY vazio (a rádio não enviou título).")
            return ""
        meta = _decode(raw.read(length).rstrip(b"\x00"))
    log.debug("Metadados ICY recebidos: %r", meta)
    return parse_icy_metadata(meta) or ""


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


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def record_sample(url: str, seconds: int, workdir: Path | None = None) -> Path:
    """Grava `seconds` segundos do stream para um ficheiro WAV mono 16 kHz."""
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
        "-t", str(seconds),
        "-vn", "-ac", "1", "-ar", "16000",
        str(out),
    ]
    log.debug("A gravar excerto: %s", " ".join(cmd))
    try:
        subprocess.run(cmd, check=True, timeout=seconds + 45, capture_output=True)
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
