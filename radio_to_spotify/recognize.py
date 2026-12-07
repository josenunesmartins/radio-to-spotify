"""Reconhecimento de música a partir de um excerto de áudio."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional, Protocol

import requests

from .song import Song

log = logging.getLogger("radio2spotify.recognize")


class Recognizer(Protocol):
    name: str

    def recognize(self, audio_path: Path) -> Song | None: ...


class ShazamRecognizer:
    """Usa o motor do Shazam através da biblioteca shazamio (gratuito, sem conta)."""

    name = "shazam"

    def recognize(self, audio_path: Path) -> Song | None:
        from shazamio import Shazam  # import tardio: só é preciso no modo áudio

        async def _run() -> dict:
            # "async with" fecha a ligação de rede no fim (sem isso o aiohttp
            # queixa-se de "Unclosed client session").
            async with Shazam() as shazam:
                return await shazam.recognize(str(audio_path))

        result = asyncio.run(_run())
        track = (result or {}).get("track")
        if not track:
            return None
        title, artist = track.get("title"), track.get("subtitle")
        if not title or not artist:
            return None
        return Song(artist=artist, title=title, source=self.name)


class AuddRecognizer:
    """Usa a API paga do AudD (https://audd.io). Precisa de AUDD_API_TOKEN."""

    name = "audd"
    endpoint = "https://api.audd.io/"

    def __init__(self, api_token: str):
        if not api_token:
            raise ValueError("Falta AUDD_API_TOKEN para usar o AudD.")
        self.api_token = api_token

    def recognize(self, audio_path: Path) -> Song | None:
        with audio_path.open("rb") as fh:
            resp = requests.post(
                self.endpoint,
                data={"api_token": self.api_token},
                files={"file": fh},
                timeout=60,
            )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != "success":
            raise RuntimeError(f"AudD devolveu erro: {payload.get('error')}")
        result = payload.get("result")
        if not result:
            return None
        return Song(artist=result["artist"], title=result["title"], source=self.name)


def shazam_available() -> bool:
    try:
        import shazamio  # noqa: F401
    except ImportError:
        return False
    return True


def build_recognizer(name: str, audd_token: Optional[str]) -> Recognizer:
    if name == "audd":
        return AuddRecognizer(audd_token or "")
    return ShazamRecognizer()
