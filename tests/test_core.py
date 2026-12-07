import threading
from pathlib import Path

import pytest

from radio_to_spotify.config import ConfigError, load_settings
from radio_to_spotify.history import History
from radio_to_spotify.song import Song, clean_for_search, fix_mojibake, normalize, parse_stream_title
from radio_to_spotify.spotify_client import TrackMatch, _score
from radio_to_spotify.stream import parse_icy_metadata
from radio_to_spotify.worker import StationWorker

ROOT = Path(__file__).resolve().parents[1]


# ---------- texto ----------

def test_parse_stream_title():
    song = parse_stream_title("SUSANA FÉLIX - MAIS OLHOS QUE BARRIGA")
    assert song == Song("SUSANA FÉLIX", "MAIS OLHOS QUE BARRIGA", "metadata")


def test_parse_stream_title_without_separator():
    assert parse_stream_title("Radio Alenquer") is None
    assert parse_stream_title("") is None


def test_fix_mojibake():
    assert fix_mojibake("JosÃ© Cid") == "José Cid"
    assert fix_mojibake("José Cid") == "José Cid"


def test_normalize_and_clean():
    assert normalize("Sérgio Godinho!") == "sergio godinho"
    assert clean_for_search("Canção (Radio Edit) feat. Alguém") == "Canção"


def test_parse_icy_metadata():
    assert parse_icy_metadata("StreamTitle='Xutos & Pontapés - Circo de Feras';StreamUrl='';") \
        == "Xutos & Pontapés - Circo de Feras"
    assert parse_icy_metadata("StreamTitle='';") is None
    assert parse_icy_metadata("nada") is None


def test_score_prefers_right_track():
    good = {"uri": "spotify:track:1", "name": "Circo de Feras",
            "artists": [{"name": "Xutos & Pontapés"}]}
    bad = {"uri": "spotify:track:2", "name": "Outra Coisa", "artists": [{"name": "Outro"}]}
    s_good = _score(good, "XUTOS & PONTAPES", "CIRCO DE FERAS")
    s_bad = _score(bad, "XUTOS & PONTAPES", "CIRCO DE FERAS")
    assert s_good.score > 0.9 > s_bad.score


# ---------- configuração ----------

def test_example_config_loads(monkeypatch, tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text((ROOT / "config.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    settings = load_settings(cfg)
    st = settings.stations[0]
    assert st.name == "Rádio Voz de Alenquer"
    assert st.interval_seconds == 60
    # padrões globais + da rádio somam-se
    assert "jingle" in st.ignore_patterns and "^radio alenquer$" in st.ignore_patterns


def test_config_env_expansion(monkeypatch, tmp_path):
    monkeypatch.setenv("MINHA_PLAYLIST", "37i9dQZF1DXcBWIGoYBM5M")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "stations:\n  - name: X\n    stream_url: http://x\n    playlist: ${MINHA_PLAYLIST}\n",
        encoding="utf-8",
    )
    assert load_settings(cfg).stations[0].playlist == "37i9dQZF1DXcBWIGoYBM5M"


def test_config_rejects_bad_source(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "stations:\n  - name: X\n    stream_url: http://x\n    playlist: p\n    source: radio\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_settings(cfg)


# ---------- worker (sem rede) ----------

class FakeSpotify:
    def __init__(self, match=True):
        self.match = match
        self.added = []
        self.contents = set()

    def find_track(self, song, min_score):
        if not self.match:
            return None
        return TrackMatch(uri=f"spotify:track:{normalize(song.title).replace(' ', '')}",
                          artist=song.artist, title=song.title, score=1.0)

    def resolve_playlist(self, playlist):
        return "PLAYLIST"

    def playlist_uris(self, pid):
        return self.contents

    def add_track(self, pid, uri):
        self.added.append(uri)
        self.contents.add(uri)


def _worker(tmp_path, monkeypatch, titles, spotify, **station_kw):
    from radio_to_spotify import worker as worker_mod
    from radio_to_spotify.config import Station

    it = iter(titles)
    monkeypatch.setattr(worker_mod, "read_icy_title", lambda url: next(it))
    station = Station(name="Teste", stream_url="http://x", playlist="p", source="metadata",
                      ignore_patterns=["^radio alenquer$"], **station_kw)
    history = History(tmp_path / "h.sqlite3")
    return StationWorker(station, history, spotify, None, threading.Event()), history


def test_worker_adds_once_and_skips_repeats(tmp_path, monkeypatch):
    sp = FakeSpotify()
    w, history = _worker(tmp_path, monkeypatch,
                         ["A - Um", "A - Um", "Radio Alenquer", "B - Dois", "A - Um"], sp)
    for _ in range(5):
        w.run_once()
    # "A - Um" volta a tocar depois, mas já está na playlist -> não duplica
    assert sp.added == ["spotify:track:um", "spotify:track:dois"]
    statuses = [r[4] for r in history.recent(10)]
    assert statuses == ["already_in_playlist", "added", "added"]


def test_worker_not_found(tmp_path, monkeypatch):
    sp = FakeSpotify(match=False)
    w, history = _worker(tmp_path, monkeypatch, ["C - Três"], sp)
    w.run_once()
    assert sp.added == []
    assert history.recent(1)[0][4] == "not_found"


# ---------- autenticação só por variáveis de ambiente ----------

def test_spotify_requires_env_vars(monkeypatch):
    from radio_to_spotify import spotify_client as sc

    for var in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "SPOTIFY_REFRESH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError, match="SPOTIFY_CLIENT_ID"):
        sc.SpotifyPlaylists()
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "secret")
    with pytest.raises(RuntimeError, match="SPOTIFY_REFRESH_TOKEN"):
        sc.SpotifyPlaylists()


def test_spotify_token_stays_in_memory(monkeypatch, tmp_path):
    from unittest import mock

    from radio_to_spotify import spotify_client as sc

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "secret")
    monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "rt")
    resp = mock.Mock()
    resp.raise_for_status = lambda: None
    resp.json.return_value = {"access_token": "AT", "expires_in": 3600,
                              "scope": sc.SCOPES, "token_type": "Bearer"}
    with mock.patch("requests.Session.post", return_value=resp):
        client = sc.SpotifyPlaylists()
    token = client.sp.auth_manager.cache_handler.get_cached_token()
    assert token["access_token"] == "AT" and token["refresh_token"] == "rt"
    assert list(tmp_path.iterdir()) == []  # nada escrito em disco


# ---------- funcionar a partir de qualquer pasta ----------

def test_find_config_order(monkeypatch, tmp_path):
    from radio_to_spotify import config as cfg

    monkeypatch.delenv("R2S_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    # sem config na pasta atual -> pasta do projeto
    assert cfg.find_config() == cfg.PROJECT_DIR / "config.yaml"
    # config na pasta atual
    (tmp_path / "config.yaml").write_text("x")
    assert cfg.find_config() == tmp_path / "config.yaml"
    # R2S_CONFIG ganha a tudo
    monkeypatch.setenv("R2S_CONFIG", "/algures/outro.yaml")
    assert str(cfg.find_config()) == "/algures/outro.yaml"


def test_data_dir_next_to_config(monkeypatch, tmp_path):
    monkeypatch.delenv("R2S_DATA_DIR", raising=False)
    proj = tmp_path / "qualquer pasta"
    proj.mkdir()
    (proj / "config.yaml").write_text(
        "stations:\n  - name: X\n    stream_url: http://x\n    playlist: p\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # chamado de outra pasta
    settings = load_settings(proj / "config.yaml")
    assert settings.database_path == proj / "data" / "history.sqlite3"


def test_station_slug_without_accents():
    from radio_to_spotify.config import Station

    assert Station(name="Rádio Voz de Alenquer", stream_url="x", playlist="p").slug \
        == "radio-voz-de-alenquer"


def test_login_token_only_prints_just_the_token(monkeypatch, capsys):
    from radio_to_spotify import cli, spotify_client

    monkeypatch.setattr(spotify_client, "interactive_login", lambda out=None: ("José", "RT-123"))
    rc = cli.cmd_login(type("A", (), {"token_only": True})(), None)
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "RT-123\n"          # só o token vai para o stdout (eval)
    assert "José" in captured.err


# ---------- motivos nos logs ----------

def test_log_reason_when_ignored_or_repeated(tmp_path, monkeypatch, caplog):
    import logging

    sp = FakeSpotify()
    w, _ = _worker(tmp_path, monkeypatch, ["Anuncio - Jingle de Natal", "A - Um", "A - Um"], sp,
                   )
    w._ignore.append(__import__("re").compile("jingle", __import__("re").I))
    with caplog.at_level(logging.DEBUG):
        for _ in range(3):
            w.run_once()
    text = caplog.text
    assert "ignorado pelo padrão 'jingle'" in text
    assert "mesma música da verificação anterior" in text
    assert "Adicionada à playlist 'p'" in text


def test_log_reason_when_match_is_weak(tmp_path, monkeypatch, caplog):
    import logging

    sp = FakeSpotify(match=False)
    sp.last_best = TrackMatch(uri="spotify:track:9", artist="Outro", title="Coisa", score=0.31)
    w, _ = _worker(tmp_path, monkeypatch, ["C - Três"], sp)
    with caplog.at_level(logging.INFO):
        w.run_once()
    assert "semelhança 0.31, abaixo do mínimo 0.60" in caplog.text


# ---------- títulos em XML (Smooth FM / Bauer Media) ----------

SMOOTH_XML = (
    '<?xml version="1.0" encoding="utf-8"?><RadioInfo><Table>'
    '<DB_ALBUM_IMAGE>/OUTROS/1200x1200bb-851764.jpg</DB_ALBUM_IMAGE>'
    '<DB_DALET_ARTIST_NAME>Rufus Thomas</DB_DALET_ARTIST_NAME>'
    '<DB_DALET_TITLE_NAME>I Want To Be Loved</DB_DALET_TITLE_NAME>'
    '<DB_LEAD_ARTIST_NAME>Rufus Thomas</DB_LEAD_ARTIST_NAME>'
    '<DB_RADIO_NAME>Smooth FM</DB_RADIO_NAME></Table>'
    '<AnimadorInfo><TITLE>João Vaz</TITLE><SHOW_NAME>João Vaz</SHOW_NAME></AnimadorInfo>'
    '</RadioInfo>'
)


def test_parse_bauer_xml_title():
    assert parse_stream_title(SMOOTH_XML) == Song("Rufus Thomas", "I Want To Be Loved", "metadata")


def test_parse_xml_without_song_is_none():
    # Entre músicas (publicidade, locutor) as etiquetas vêm vazias: não é música.
    empty = SMOOTH_XML.replace("Rufus Thomas", "").replace("I Want To Be Loved", "")
    assert parse_stream_title(empty) is None


def test_parse_xml_entities_and_icy_wrapper():
    xml = SMOOTH_XML.replace("I Want To Be Loved", "Love &amp; Happiness")
    meta = f"StreamTitle='{xml}';StreamUrl='https://listenapi.planetradio.co.uk/x';"
    assert parse_icy_metadata(meta) == xml
    assert parse_stream_title(xml).title == "Love & Happiness"
