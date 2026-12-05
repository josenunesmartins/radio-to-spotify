"""Representação de uma música detetada e funções de texto."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class Song:
    artist: str
    title: str
    source: str = ""  # "metadata", "shazam" ou "audd"

    @property
    def key(self) -> str:
        """Chave normalizada para detetar repetições."""
        return f"{normalize(self.artist)}|{normalize(self.title)}"

    def __str__(self) -> str:
        return f"{self.artist} - {self.title}"


_FEAT = re.compile(r"\s*[\(\[]?\b(feat\.?|ft\.?|featuring|com)\b.*$", re.IGNORECASE)
_BRACKETS = re.compile(r"[\(\[].*?[\)\]]")


def normalize(text: str) -> str:
    """Minúsculas, sem acentos, sem pontuação nem espaços repetidos."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def clean_for_search(text: str) -> str:
    """Tira 'feat. X', '(Radio Edit)' etc. para pesquisar no Spotify."""
    text = _FEAT.sub("", text)
    text = _BRACKETS.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" -")


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def fix_mojibake(text: str) -> str:
    """Corrige texto UTF-8 que foi lido como Latin-1 (ex.: 'JosÃ©' -> 'José')."""
    if "Ã" in text or "Â" in text:
        try:
            return text.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return text


def parse_stream_title(raw: str) -> Song | None:
    """Converte 'ARTISTA - TÍTULO' (formato habitual do Icecast/Shoutcast) numa Song."""
    raw = fix_mojibake(raw).strip()
    if not raw:
        return None
    for sep in (" - ", " – ", " — ", " / "):
        if sep in raw:
            artist, title = raw.split(sep, 1)
            artist, title = artist.strip(), title.strip()
            if artist and title:
                return Song(artist=artist, title=title, source="metadata")
    return None
