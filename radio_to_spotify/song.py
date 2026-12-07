"""Representação de uma música detetada e funções de texto."""

from __future__ import annotations

import html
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


# Etiquetas de artista e título usadas por rádios que enviam XML no StreamTitle,
# por ordem de preferência. Ex.: Bauer Media (Smooth FM, Rádio Comercial, M80...):
#   <RadioInfo><Table><DB_DALET_ARTIST_NAME>Rufus Thomas</DB_DALET_ARTIST_NAME>
#   <DB_DALET_TITLE_NAME>I Want To Be Loved</DB_DALET_TITLE_NAME>...
_XML_ARTIST_TAGS = ("DB_DALET_ARTIST_NAME", "DB_LEAD_ARTIST_NAME", "artist", "ARTIST", "Artist")
_XML_TITLE_TAGS = ("DB_DALET_TITLE_NAME", "title", "TITLE", "Title", "song", "SONG")


def _xml_tag(text: str, tags: tuple[str, ...]) -> str:
    """Primeiro valor não vazio de uma das etiquetas (sem interpretar o XML todo)."""
    for tag in tags:
        m = re.search(rf"<{tag}(?:\s[^>]*)?>(.*?)</{tag}>", text, re.DOTALL)
        if m:
            value = m.group(1).strip()
            if value.startswith("<![CDATA[") and value.endswith("]]>"):
                value = value[9:-3].strip()
            value = html.unescape(value).strip()
            if value:
                return value
    return ""


def parse_xml_title(raw: str) -> Song | None:
    """Lê artista e título de um StreamTitle em XML."""
    # Nas rádios Bauer, o bloco <AnimadorInfo> tem um <TITLE> que é o nome do
    # locutor, não da música: procura-se só dentro de <Table>, se existir.
    table = re.search(r"<Table>(.*?)</Table>", raw, re.DOTALL)
    scope = table.group(1) if table else raw
    artist = _xml_tag(scope, _XML_ARTIST_TAGS)
    title = _xml_tag(scope, _XML_TITLE_TAGS)
    if artist and title:
        return Song(artist=artist, title=title, source="metadata")
    return None


def stream_program_name(raw: str | None) -> str | None:
    """Nome do programa que a rádio envia no stream, se houver.

    - XML (Bauer Media, ex.: Smooth FM): <SHOW_NAME> do bloco <AnimadorInfo>.
    - Texto simples que não é "Artista - Título" (ex.: RUC envia "Mel E Tal"):
      o próprio texto é o nome do programa.
    """
    if not raw:
        return None
    raw = fix_mojibake(raw).strip()
    if raw.startswith("<"):
        info = re.search(r"<AnimadorInfo>(.*?)</AnimadorInfo>", raw, re.DOTALL)
        name = _xml_tag(info.group(1) if info else raw, ("SHOW_NAME", "PROGRAM", "program"))
        return name or None
    if parse_stream_title(raw) is not None:
        return None  # é uma música, não um programa
    return raw or None


def parse_stream_title(raw: str) -> Song | None:
    """Converte o StreamTitle numa Song.

    Aceita 'ARTISTA - TÍTULO' (formato habitual do Icecast/Shoutcast) e XML com
    etiquetas de artista e título (ex.: rádios da Bauer Media, como a Smooth FM).
    """
    raw = fix_mojibake(raw).strip()
    if not raw:
        return None
    if raw.startswith("<"):
        return parse_xml_title(raw)
    for sep in (" - ", " – ", " — ", " / "):
        if sep in raw:
            artist, title = raw.split(sep, 1)
            artist, title = artist.strip(), title.strip()
            if artist and title:
                return Song(artist=artist, title=title, source="metadata")
    return None
