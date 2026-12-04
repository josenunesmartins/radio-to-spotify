"""Integração com o Spotify: autenticação, pesquisa e playlists."""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import spotipy
from spotipy.cache_handler import CacheFileHandler
from spotipy.oauth2 import SpotifyOAuth

from .song import Song, clean_for_search, normalize, similarity

log = logging.getLogger(__name__)

SCOPES = "playlist-read-private playlist-modify-public playlist-modify-private"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
_PLAYLIST_ID = re.compile(r"^[A-Za-z0-9]{22}$")
_PLAYLIST_URL = re.compile(r"open\.spotify\.com/playlist/([A-Za-z0-9]{22})")


@dataclass
class TrackMatch:
    uri: str
    artist: str
    title: str
    score: float

    def __str__(self) -> str:
        return f"{self.artist} - {self.title}"


def build_auth(cache_path: Path, open_browser: bool = False) -> SpotifyOAuth:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError(
            "Faltam SPOTIFY_CLIENT_ID e SPOTIFY_CLIENT_SECRET (ver README, secção Spotify)."
        )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    return SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=os.environ.get("SPOTIFY_REDIRECT_URI", DEFAULT_REDIRECT_URI),
        scope=SCOPES,
        cache_handler=CacheFileHandler(cache_path=str(cache_path)),
        open_browser=open_browser,
    )


def interactive_login(cache_path: Path) -> str:
    """Faz o login uma vez e guarda o token. Funciona também num servidor sem browser."""
    auth = build_auth(cache_path, open_browser=False)
    if auth.validate_token(auth.cache_handler.get_cached_token()):
        log.info("Já existe um token válido em %s", cache_path)
    else:
        url = auth.get_authorize_url()
        print("\n1) Abre este endereço no browser e autoriza o acesso:\n")
        print(f"   {url}\n")
        print("2) No fim vais parar a uma página que não abre (127.0.0.1). É normal.")
        print("   Copia o endereço COMPLETO dessa página e cola-o aqui.\n")
        redirected = input("Endereço: ").strip()
        code = auth.parse_response_code(redirected)
        auth.get_access_token(code, as_dict=False, check_cache=False)
    sp = spotipy.Spotify(auth_manager=auth)
    me = sp.current_user()
    return me.get("display_name") or me["id"]


class SpotifyPlaylists:
    def __init__(self, cache_path: Path):
        auth = build_auth(cache_path, open_browser=False)
        if not auth.validate_token(auth.cache_handler.get_cached_token()):
            raise RuntimeError(
                "Ainda não há login no Spotify. Corre primeiro: python -m radio2spotify login"
            )
        self.sp = spotipy.Spotify(auth_manager=auth, requests_timeout=20, retries=3)
        self._lock = threading.Lock()
        self._playlist_ids: dict[str, str] = {}
        self._playlist_contents: dict[str, set[str]] = {}

    # ---------- playlists ----------

    def resolve_playlist(self, playlist: str) -> str:
        """Aceita ID, link ou nome. Se for um nome que não existe, cria a playlist."""
        with self._lock:
            if playlist in self._playlist_ids:
                return self._playlist_ids[playlist]
            m = _PLAYLIST_URL.search(playlist)
            if m:
                pid = m.group(1)
            elif playlist.startswith("spotify:playlist:"):
                pid = playlist.rsplit(":", 1)[1]
            elif _PLAYLIST_ID.match(playlist):
                pid = playlist
            else:
                pid = self._find_or_create_by_name(playlist)
            self._playlist_ids[playlist] = pid
            return pid

    def _find_or_create_by_name(self, name: str) -> str:
        me = self.sp.current_user()["id"]
        results = self.sp.current_user_playlists(limit=50)
        while results:
            for pl in results["items"]:
                if pl and pl["name"] == name and pl["owner"]["id"] == me:
                    log.info("Playlist encontrada: %s (%s)", name, pl["id"])
                    return pl["id"]
            results = self.sp.next(results) if results.get("next") else None
        created = self.sp.current_user_playlist_create(
            name,
            public=False,
            description="Músicas que tocaram na rádio, adicionadas por radio-to-spotify.",
        )
        log.info("Playlist criada: %s (%s)", name, created["id"])
        return created["id"]

    def playlist_uris(self, playlist_id: str) -> set[str]:
        with self._lock:
            if playlist_id in self._playlist_contents:
                return self._playlist_contents[playlist_id]
            uris: set[str] = set()
            page = self.sp.playlist_items(playlist_id, limit=100)
            while page:
                for entry in page.get("items", []):
                    # A API de 2026 chama-lhe "item"; versões antigas chamavam "track".
                    obj = (entry or {}).get("item") or (entry or {}).get("track")
                    if obj and obj.get("uri"):
                        uris.add(obj["uri"])
                page = self.sp.next(page) if page.get("next") else None
            self._playlist_contents[playlist_id] = uris
            return uris

    def add_track(self, playlist_id: str, uri: str) -> None:
        self.sp.playlist_add_items(playlist_id, [uri])
        with self._lock:
            self._playlist_contents.setdefault(playlist_id, set()).add(uri)

    # ---------- pesquisa ----------

    def find_track(self, song: Song, min_score: float) -> TrackMatch | None:
        artist = clean_for_search(song.artist)
        title = clean_for_search(song.title)
        queries = [f'track:"{title}" artist:"{artist}"', f"{artist} {title}"]
        best: TrackMatch | None = None
        seen: set[str] = set()
        for query in queries:
            items = self.sp.search(q=query, type="track", limit=10)["tracks"]["items"]
            for item in items:
                if not item or item["uri"] in seen:
                    continue
                seen.add(item["uri"])
                match = _score(item, artist, title)
                if best is None or match.score > best.score:
                    best = match
            if best and best.score >= 0.9:
                break
        if best and best.score >= min_score:
            return best
        if best:
            log.info("Melhor resultado no Spotify era fraco (%.2f): %s", best.score, best)
        return None


def _score(item: dict, artist: str, title: str) -> TrackMatch:
    item_artists = [a["name"] for a in item.get("artists", [])]
    item_title = clean_for_search(item["name"])
    title_score = similarity(title, item_title)
    if normalize(title) and normalize(title) in normalize(item_title):
        title_score = max(title_score, 0.9)
    artist_score = max((similarity(artist, a) for a in item_artists), default=0.0)
    # Artista "A & B" ou "A, B": basta um coincidir.
    for part in re.split(r"\s*(?:&|,| e | x | and )\s*", artist, flags=re.IGNORECASE):
        if part:
            artist_score = max(artist_score, *(similarity(part, a) for a in item_artists or [""]))
    score = 0.6 * title_score + 0.4 * artist_score
    return TrackMatch(
        uri=item["uri"],
        artist=", ".join(item_artists),
        title=item["name"],
        score=round(score, 3),
    )
