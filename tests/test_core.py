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
    assert st.interval_seconds == 120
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
    monkeypatch.setattr(worker_mod, "read_icy_title", lambda url, **kw: next(it))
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


# ---------- programas: uma playlist por programa ----------

from datetime import datetime

from radio_to_spotify.programs import (Program, ProgramConfigError, ScheduleSlot,
                                       parse_programs, resolve_program)
from radio_to_spotify.song import stream_program_name

SEG_12H = datetime(2026, 12, 7, 12, 30)   # segunda-feira, 12:30
SEG_0030 = datetime(2026, 12, 7, 0, 30)   # segunda-feira, 00:30
DOM_23H = datetime(2026, 12, 6, 23, 30)   # domingo, 23:30


def test_schedule_slot_simple_and_overnight():
    s = ScheduleSlot.parse({"days": ["seg"], "hours": "12:00-13:00"})
    assert s.covers(SEG_12H) and not s.covers(SEG_0030)
    noite = ScheduleSlot.parse({"days": "dom", "hours": "23:00-01:00"})  # passa a meia-noite
    assert noite.covers(DOM_23H) and noite.covers(SEG_0030)
    assert not noite.covers(SEG_12H)
    ate_meia_noite = ScheduleSlot.parse({"days": "sun", "hours": "23:00-00:00"})
    assert ate_meia_noite.covers(DOM_23H) and not ate_meia_noite.covers(SEG_0030)


def test_schedule_days_aliases():
    assert ScheduleSlot.parse({"days": "todos", "hours": "10:00-11:00"}).days == tuple(range(7))
    assert ScheduleSlot.parse({"days": ["Sáb", "domingo"], "hours": "1:00-2:00"}).days == (5, 6)
    with pytest.raises(ProgramConfigError):
        ScheduleSlot.parse({"days": "xpto", "hours": "10:00-11:00"})


def test_parse_programs_validation():
    with pytest.raises(ProgramConfigError, match="match"):
        parse_programs([{"name": "A", "playlist": "p"}], "RUC")
    with pytest.raises(ProgramConfigError, match="playlist"):
        parse_programs([{"name": "A", "match": "a"}], "RUC")
    with pytest.raises(ProgramConfigError, match="desconhecidos"):
        parse_programs([{"name": "A", "match": "a", "playlist": "p", "hora": 1}], "RUC")


def test_resolve_by_stream_name_accents_and_case():
    progs = parse_programs([
        {"name": "Malandragem", "match": "^malandragem ó", "playlist": "pm"},
        {"name": "Mel e Tal", "match": "^mel e tal", "playlist": "pmt"},
    ], "RUC")
    prog, how = resolve_program(progs, SEG_12H, "Mel E Tal")
    assert prog.name == "Mel e Tal" and "nome no stream" in how
    prog, _ = resolve_program(progs, SEG_12H, "MALANDRAGEM O MALANDRAGEM")  # sem acento
    assert prog.name == "Malandragem"
    assert resolve_program(progs, SEG_12H, "Café Olé") == (None, "")


def test_resolve_by_schedule_and_order():
    progs = parse_programs([
        {"name": "Primeiro", "schedule": [{"days": "seg", "hours": "12:00-13:00"}],
         "playlist": "p1"},
        {"name": "Segundo", "match": "malandragem", "playlist": "p2"},
    ], "RUC")
    prog, how = resolve_program(progs, SEG_12H, "Malandragem Ó Malandragem")
    assert prog.name == "Primeiro" and how == "grelha"   # o primeiro da lista ganha


def test_stream_program_name():
    assert stream_program_name("Mel E Tal") == "Mel E Tal"
    assert stream_program_name("Artista - Música") is None        # é uma música
    assert stream_program_name("") is None
    assert stream_program_name(SMOOTH_XML) == "João Vaz"          # <SHOW_NAME> da Bauer


def test_station_needs_playlist_or_programs(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("stations:\n  - name: X\n    stream_url: http://x\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="playlist"):
        load_settings(cfg)
    cfg.write_text(
        "stations:\n  - name: X\n    stream_url: http://x\n    programs:\n"
        "      - name: P\n        match: p\n        playlist: pp\n", encoding="utf-8")
    st = load_settings(cfg).stations[0]
    assert st.playlist is None and st.programs[0].playlist == "pp"


def _program_worker(tmp_path, monkeypatch, titles, programs, default=None, sp=None):
    """Rádio em modo áudio: o stream envia o nome do programa e o 'Shazam' (falso)
    devolve sempre a mesma música."""
    from radio_to_spotify import worker as worker_mod
    from radio_to_spotify.config import Station

    it = iter(titles)
    monkeypatch.setattr(worker_mod, "read_icy_title", lambda url, **kw: next(it))

    class FakeRecognizer:
        name = "shazam"
        songs = iter([Song("Artista", f"Música {i}", "shazam") for i in range(10)])

        def recognize(self, path):
            return next(self.songs)

    monkeypatch.setattr(worker_mod, "record_sample", lambda *a, **k: tmp_path / "x.wav")
    station = Station(name="RUC", stream_url="http://x", playlist=default, source="audio",
                      programs=parse_programs(programs, "RUC"))
    history = History(tmp_path / "h.sqlite3")
    w = StationWorker(station, history, sp or FakeSpotify(), FakeRecognizer(),
                      threading.Event())
    return w, history


PROGS = [{"name": "Mel e Tal", "match": "^mel e tal", "playlist": "pl-mel"},
         {"name": "Café Olé", "match": "caf[eé] ol[eé]", "playlist": "pl-cafe",
          "also_default": True}]


def test_song_goes_to_program_playlist(tmp_path, monkeypatch):
    sp = FakeSpotify()
    added = []
    sp.add_track = lambda pid, uri: added.append((pid, uri))
    sp.resolve_playlist = lambda ref: f"id:{ref}"
    w, history = _program_worker(tmp_path, monkeypatch,
                                 ["Mel E Tal", "Café Olé", "Outro Programa"], PROGS,
                                 default="pl-geral", sp=sp)
    for _ in range(3):
        w.run_once()
    assert [pid for pid, _ in added] == [
        "id:pl-mel",                      # Mel e Tal -> só a do programa
        "id:pl-cafe", "id:pl-geral",      # Café Olé -> programa + geral (also_default)
        "id:pl-geral",                    # programa sem configuração -> geral
    ]
    rows = history.recent_detailed(10)[::-1]
    assert [(r["program"], r["playlist"], r["status"]) for r in rows] == [
        ("Mel e Tal", "pl-mel", "added"),
        ("Café Olé", "pl-cafe", "added"),
        ("Café Olé", "pl-geral", "added"),
        (None, "pl-geral", "added"),
    ]


def test_no_default_playlist_records_history_only(tmp_path, monkeypatch, caplog):
    import logging

    sp = FakeSpotify()
    w, history = _program_worker(tmp_path, monkeypatch, ["Outro Programa"], PROGS,
                                 default=None, sp=sp)
    with caplog.at_level(logging.INFO):
        w.run_once()
    assert sp.added == []
    row = history.recent_detailed(1)[0]
    assert row["status"] == "no_playlist" and row["program"] == "Outro Programa"
    assert "não tem playlist por omissão" in caplog.text


def test_program_name_kept_during_ads(tmp_path, monkeypatch):
    sp = FakeSpotify()
    sp.resolve_playlist = lambda ref: ref
    w, history = _program_worker(tmp_path, monkeypatch, ["Mel E Tal", ""], PROGS, sp=sp)
    w.run_once()
    w.run_once()   # título vazio (publicidade): continua a ser o mesmo programa
    assert [r["program"] for r in history.recent_detailed(5)] == ["Mel e Tal", "Mel e Tal"]


def test_history_migrates_old_database(tmp_path):
    import sqlite3

    db = tmp_path / "old.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""CREATE TABLE plays (id INTEGER PRIMARY KEY AUTOINCREMENT,
        played_at TEXT NOT NULL, station TEXT NOT NULL, artist TEXT NOT NULL,
        title TEXT NOT NULL, song_key TEXT NOT NULL, detected_by TEXT NOT NULL,
        spotify_uri TEXT, status TEXT NOT NULL);
        INSERT INTO plays (played_at, station, artist, title, song_key, detected_by, status)
        VALUES ('2026-12-01', 'RUC', 'A', 'B', 'a|b', 'shazam', 'added');""")
    con.commit(); con.close()
    old = History(db, readonly=True).recent_detailed(5)       # só leitura, sem colunas novas
    assert old[0]["program"] is None
    h = History(db)                                           # escrita: acrescenta as colunas
    h.record("RUC", Song("C", "D"), "added", program="Mel e Tal", playlist="p")
    assert h.recent_detailed(1)[0]["program"] == "Mel e Tal"


# ---------- ligação contínua ao stream ----------

import http.server
import socketserver
import time as _time

from radio_to_spotify.stream import StreamListener, decode_sample, parse_icy_fields


class _FakeRadio:
    """Servidor ICY de teste: 1 bloco = 1 segundo (icy-br 8 kbps, metaint 1000).
    Cada ligação começa com `preroll` segundos de publicidade (título vazio) e
    depois envia os títulos de `titles` (um por bloco a partir daí)."""

    def __init__(self, titles, preroll=10, extra=None):
        radio = self
        self.connections = 0

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                radio.connections += 1
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("icy-br", "8")
                self.send_header("icy-metaint", "1000")
                self.end_headers()
                blocks = [""] * preroll + list(titles)
                try:
                    for i, title in enumerate(blocks):
                        self.wfile.write(bytes([i % 256]) * 1000)
                        meta = f"StreamTitle='{title}';"
                        if extra and i in extra:
                            meta += extra[i]
                        meta = meta.encode()
                        meta += b"\0" * ((16 - len(meta) % 16) % 16)
                        self.wfile.write(bytes([len(meta) // 16]) + meta)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *a):
                pass

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/stream"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _wait(cond, seconds=5):
    end = _time.monotonic() + seconds
    while _time.monotonic() < end:
        if cond():
            return True
        _time.sleep(0.05)
    return False


def test_parse_icy_fields_ad_marker():
    f = parse_icy_fields("StreamTitle='';adw_ad='true';durationMilliseconds='21824';")
    assert f == {"StreamTitle": "", "adw_ad": "true", "durationMilliseconds": "21824"}


def test_listener_skips_preroll_and_reports_titles():
    radio = _FakeRadio(["A - Um"] * 5 + ["B - Dois"] * 5, preroll=10)
    titles = []
    lst = StreamListener(radio.url, "teste", buffer_seconds=60, preroll_seconds=10,
                         on_title=titles.append, max_backoff=60)
    lst.start()
    try:
        assert _wait(lambda: "B - Dois" in titles)
        assert titles[:3] == ["", "A - Um", "B - Dois"]   # publicidade primeiro (vazio)
        assert lst.has_icy and lst.bitrate_kbps == 8 and lst.bufferable
        assert lst.clean_seconds() == pytest.approx(10, abs=1)    # 20 s - 10 s de preroll
        data = lst.snapshot(5)
        assert data is not None and len(data) == 5000              # últimos 5 s
        assert lst.snapshot(15) is None                            # não há 15 s limpos
    finally:
        lst.stop(); lst.join(5); radio.close()


def test_listener_marks_ads_from_metadata():
    radio = _FakeRadio(["A - Um"] * 20, preroll=0,
                       extra={5: "adw_ad='true';durationMilliseconds='10000';"})
    lst = StreamListener(radio.url, "teste", max_backoff=60)
    lst.start()
    try:
        assert _wait(lambda: lst._stream_t >= 20)
        # publicidade marcada no bloco 5 (~6 s) durante 10 s: áudio limpo só depois
        assert lst.clean_seconds() == pytest.approx(20 - 17, abs=1)
    finally:
        lst.stop(); lst.join(5); radio.close()


def test_listener_reconnects():
    radio = _FakeRadio(["A - Um"] * 2, preroll=0)
    lst = StreamListener(radio.url, "teste", max_backoff=1)
    lst._stopping.wait = lambda t: lst._stopping.is_set()   # sem esperar entre ligações
    lst.start()
    try:
        assert _wait(lambda: lst.connections >= 2)
    finally:
        lst.stop(); lst.join(5); radio.close()


def test_worker_continuous_metadata_with_preroll(tmp_path):
    from radio_to_spotify.config import Station

    radio = _FakeRadio(["Xutos - Circo"] * 3 + ["Rui Veloso - Chico"] * 3, preroll=10)
    station = Station(name="Voz", stream_url=radio.url, playlist="p", source="metadata",
                      preroll_seconds=10)
    sp = FakeSpotify()
    w = StationWorker(station, History(tmp_path / "h.sqlite3"), sp, None, threading.Event())
    try:
        w.run(deadline=_time.monotonic() + 3)      # --minutes, em ponto pequeno
    finally:
        radio.close()
    # As duas músicas chegaram pelos metadados, depois da publicidade, numa só ligação.
    assert sp.added == ["spotify:track:circo", "spotify:track:chico"]
    assert radio.connections == 1


def test_worker_stops_after_runs(tmp_path):
    from radio_to_spotify.config import Station

    radio = _FakeRadio(["Xutos - Circo"] * 200, preroll=0)
    station = Station(name="Voz", stream_url=radio.url, playlist="p", source="metadata",
                      interval_seconds=15)
    w = StationWorker(station, History(tmp_path / "h.sqlite3"), FakeSpotify(), None,
                      threading.Event())
    start = _time.monotonic()
    try:
        w.run(max_runs=1)                          # --once
    finally:
        radio.close()
    assert _time.monotonic() - start < 10          # não espera pelo intervalo seguinte
    assert not w.listener.is_alive()


def test_decode_sample_from_a_slice_of_mp3(tmp_path):
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("sem ffmpeg")
    mp3 = tmp_path / "a.mp3"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=10", "-b:a", "64k", str(mp3)], check=True)
    data = mp3.read_bytes()
    piece = data[len(data) // 3: len(data) // 3 + 40000]   # cortado a meio de um frame
    wav = decode_sample(piece, ".mp3", 4, tmp_path)
    assert wav.exists() and wav.stat().st_size > 10000


# ---------- #1: falhas passageiras do Spotify não fazem perder músicas ----------

def test_retrying_recovers_from_transient_errors(monkeypatch):
    import requests

    from radio_to_spotify import spotify_client as sc

    monkeypatch.setattr(sc, "RETRY_DELAYS", (0, 0, 0))
    calls = []

    class Client:
        def search(self, q):
            calls.append(q)
            if len(calls) < 3:
                raise requests.exceptions.ConnectionError("Remote end closed connection")
            return "ok"

        def bad(self):
            raise ValueError("não é de rede")

        def down(self):
            raise requests.exceptions.Timeout("sem resposta")

    r = sc._Retrying(Client())
    assert r.search("x") == "ok" and len(calls) == 3
    with pytest.raises(ValueError):                 # erros que não são de rede: sem novas tentativas
        r.bad()
    with pytest.raises(sc.SpotifyUnavailable, match="4 tentativas"):
        r.down()


def test_token_refresh_disconnect_is_retried(monkeypatch):
    """Reproduz a issue #1: o Spotify fecha a ligação ao renovar o token, a meio da pesquisa."""
    from unittest import mock

    import requests

    from radio_to_spotify import spotify_client as sc

    monkeypatch.setattr(sc, "RETRY_DELAYS", (0, 0, 0))
    for var, val in (("SPOTIFY_CLIENT_ID", "id"), ("SPOTIFY_CLIENT_SECRET", "s"),
                     ("SPOTIFY_REFRESH_TOKEN", "rt")):
        monkeypatch.setenv(var, val)

    def token_response():
        r = mock.Mock(status_code=200)
        r.raise_for_status = lambda: None
        r.json.return_value = {"access_token": "AT", "expires_in": 3600,
                               "scope": sc.SCOPES, "token_type": "Bearer"}
        return r

    disconnect = requests.exceptions.ConnectionError(
        "('Connection aborted.', RemoteDisconnected('Remote end closed connection'))")
    search = mock.Mock(status_code=200, headers={}, text="{}", reason="OK")
    search.raise_for_status = lambda: None
    search.json.return_value = {"tracks": {"items": [
        {"uri": "spotify:track:1", "name": "Walking On Sunshine",
         "artists": [{"name": "Katrina and the Waves"}]}]}}
    with mock.patch("requests.Session.post",
                    side_effect=[token_response(), disconnect, token_response()]), \
         mock.patch("requests.Session.request", return_value=search):
        client = sc.SpotifyPlaylists()
        client.sp.auth_manager.cache_handler.token_info["expires_at"] = 0   # token expirado
        match = client.find_track(Song("Katrina and the Waves", "Walking On Sunshine"), 0.6)
    assert match is not None and match.uri == "spotify:track:1"


def test_song_stays_pending_while_spotify_is_down(tmp_path, monkeypatch, caplog):
    import logging

    from radio_to_spotify.spotify_client import SpotifyUnavailable

    sp = FakeSpotify()
    down = {"n": 1}
    real_find = sp.find_track

    def find_track(song, min_score):
        if down["n"]:
            down["n"] -= 1
            raise SpotifyUnavailable("o Spotify não respondeu depois de 4 tentativas")
        return real_find(song, min_score)

    sp.find_track = find_track
    w, history = _worker(tmp_path, monkeypatch, ["Katrina - Sunshine", "Katrina - Sunshine"], sp)
    with caplog.at_level(logging.INFO):
        w.check()                    # Spotify em baixo: fica pendente, não se perde
        assert sp.added == [] and len(w._pending) == 1
        assert history.recent(1)[0][4] == "error"
        w.check()                    # Spotify de volta: a pendente é adicionada
    assert sp.added == ["spotify:track:sunshine"] and w._pending == []
    assert [r[4] for r in history.recent(5)][:2] == ["added", "error"]
    assert "Fica pendente" in caplog.text
