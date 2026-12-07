"""Integração com o Spotify: autenticação, pesquisa e playlists."""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass

import requests
import spotipy
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth

from .song import Song, clean_for_search, normalize, similarity

log = logging.getLogger("radio2spotify.spotify")

SCOPES = "playlist-read-private playlist-modify-public playlist-modify-private"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
_PLAYLIST_ID = re.compile(r"^[A-Za-z0-9]{22}$")
_PLAYLIST_URL = re.compile(r"open\.spotify\.com/playlist/([A-Za-z0-9]{22})")


# Esperas (segundos) entre tentativas quando o Spotify falha por um problema passageiro.
RETRY_DELAYS = (2, 5, 15)
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class SpotifyUnavailable(RuntimeError):
    """O Spotify não respondeu, mesmo depois de várias tentativas."""


def is_transient(exc: BaseException) -> bool:
    """Erro de rede ou do lado do Spotify, que pode passar se se tentar de novo."""
    if isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return True
    if isinstance(exc, spotipy.SpotifyException):
        return exc.http_status in _TRANSIENT_STATUS
    return False


class _Retrying:
    """Envolve o cliente do spotipy: cada chamada é tentada de novo (com esperas
    crescentes) quando falha por um problema passageiro, incluindo a renovação do
    token, que o spotipy faz sem novas tentativas."""

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        attr = getattr(self._client, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            for attempt, delay in enumerate((*RETRY_DELAYS, None), start=1):
                try:
                    return attr(*args, **kwargs)
                except Exception as exc:
                    if not is_transient(exc):
                        raise
                    if delay is None:
                        raise SpotifyUnavailable(
                            f"o Spotify não respondeu depois de {attempt} tentativas "
                            f"({type(exc).__name__}: {exc})") from exc
                    log.warning("Spotify: falha passageira em %s (%s). Nova tentativa %d/%d "
                                "daqui a %ss.", name, type(exc).__name__, attempt + 1,
                                len(RETRY_DELAYS) + 1, delay)
                    time.sleep(delay)
        return call


@dataclass
class TrackMatch:
    uri: str
    artist: str
    title: str
    score: float

    def __str__(self) -> str:
        return f"{self.artist} - {self.title}"


class EnvTokenCache(MemoryCacheHandler):
    """Guarda o token só em memória, a partir de SPOTIFY_REFRESH_TOKEN. Nada vai para disco."""

    def __init__(self, refresh_token: str | None):
        token_info = None
        if refresh_token:
            # expires_at=0 obriga o spotipy a pedir logo um access token novo.
            token_info = {
                "access_token": "",
                "refresh_token": refresh_token,
                "expires_at": 0,
                "scope": SCOPES,
                "token_type": "Bearer",
            }
        super().__init__(token_info)
        self._initial_refresh_token = refresh_token

    def save_token_to_cache(self, token_info):
        new_rt = (token_info or {}).get("refresh_token")
        if self._initial_refresh_token and new_rt and new_rt != self._initial_refresh_token:
            log.warning(
                "O Spotify emitiu um refresh token novo. Atualiza a variável de ambiente "
                "SPOTIFY_REFRESH_TOKEN (corre 'radio2spotify login') antes do "
                "próximo arranque."
            )
            self._initial_refresh_token = new_rt
        super().save_token_to_cache(token_info)


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Falta a variável de ambiente {name}. Define-a antes de arrancar "
            "(ver docs/spotify-app.md)."
        )
    return value


def build_auth(refresh_token: str | None = None) -> SpotifyOAuth:
    """Credenciais lidas exclusivamente de variáveis de ambiente."""
    return SpotifyOAuth(
        client_id=_require_env("SPOTIFY_CLIENT_ID"),
        client_secret=_require_env("SPOTIFY_CLIENT_SECRET"),
        redirect_uri=os.environ.get("SPOTIFY_REDIRECT_URI", DEFAULT_REDIRECT_URI),
        scope=SCOPES,
        cache_handler=EnvTokenCache(refresh_token),
        open_browser=False,
    )


def interactive_login(out=None) -> tuple[str, str]:
    """Autoriza o acesso e devolve (nome do utilizador, refresh token).

    O token não é guardado em lado nenhum. As instruções vão para `out`
    (por omissão o terminal), para que o stdout possa levar só o token.
    """
    out = out or sys.stdout
    auth = build_auth()
    url = auth.get_authorize_url()
    print("\n1) Abre este endereço no browser e autoriza o acesso:\n", file=out)
    print(f"   {url}\n", file=out)
    print("2) No fim vais parar a uma página que não abre (127.0.0.1). É normal.", file=out)
    print("   Copia o endereço COMPLETO dessa página e cola-o aqui.\n", file=out)
    out.write("Endereço: ")
    out.flush()
    redirected = sys.stdin.readline().strip()
    if not redirected:
        raise RuntimeError("Não foi colado nenhum endereço; login cancelado.")
    code = auth.parse_response_code(redirected)
    token_info = auth.get_access_token(code, as_dict=True, check_cache=False)
    sp = spotipy.Spotify(auth_manager=auth)
    me = sp.current_user()
    return me.get("display_name") or me["id"], token_info["refresh_token"]


class SpotifyPlaylists:
    def __init__(self):
        for var in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET"):
            _require_env(var)
        auth = build_auth(_require_env("SPOTIFY_REFRESH_TOKEN"))
        if not _Retrying(auth).validate_token(auth.cache_handler.get_cached_token()):
            raise RuntimeError(
                "O SPOTIFY_REFRESH_TOKEN não é válido. Gera um novo com: "
                "radio2spotify login"
            )
        self.sp = _Retrying(spotipy.Spotify(auth_manager=auth, requests_timeout=20, retries=3))
        self._lock = threading.Lock()
        self.last_best: TrackMatch | None = None
        self.last_count = 0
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
            log.debug("Playlist %r -> id %s", playlist, pid)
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
        """Procura a música. Deixa em self.last_best / self.last_count o melhor
        candidato e o número de resultados, para explicar porque não foi aceite."""
        artist = clean_for_search(song.artist)
        title = clean_for_search(song.title)
        queries = [f'track:"{title}" artist:"{artist}"', f"{artist} {title}"]
        best: TrackMatch | None = None
        seen: set[str] = set()
        for query in queries:
            items = self.sp.search(q=query, type="track", limit=10)["tracks"]["items"]
            log.debug("Pesquisa no Spotify: %s -> %d resultado(s)", query, len(items))
            for item in items:
                if not item or item["uri"] in seen:
                    continue
                seen.add(item["uri"])
                match = _score(item, artist, title)
                log.debug("    %.2f  %s  (%s)", match.score, match, match.uri)
                if best is None or match.score > best.score:
                    best = match
            if best and best.score >= 0.9:
                break
        self.last_best, self.last_count = best, len(seen)
        if best:
            log.debug("Melhor resultado: %s (semelhança %.2f; mínimo aceite %.2f)",
                      best, best.score, min_score)
        if best and best.score >= min_score:
            return best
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
