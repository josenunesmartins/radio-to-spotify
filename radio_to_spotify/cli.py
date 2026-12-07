"""Linha de comandos: login, run, check, history."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time

from . import __version__
from .config import ConfigError, Settings, Station, find_config, load_settings
from .history import History
from .recognize import build_recognizer, shazam_available
from .song import parse_stream_title, stream_program_name
from .stream import ffmpeg_available, read_icy_title

log = logging.getLogger("radio2spotify")


def _setup_logging(verbose: bool) -> None:
    # Em detalhe (-v), cada linha diz de que rádio é ([nome-da-radio]): com várias
    # rádios a correr ao mesmo tempo, as linhas misturam-se.
    fmt = ("%(asctime)s %(levelname)-5s [%(threadName)s] %(message)s" if verbose
           else "%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format=fmt,
                        datefmt="%Y-%m-%d %H:%M:%S")
    for noisy in ("urllib3", "spotipy", "asyncio", "aiohttp", "aiohttp_retry", "shazamio",
                  "shazamio_core"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _select(settings: Settings, only: list[str] | None) -> list[Station]:
    stations = [s for s in settings.stations if s.enabled]
    if only:
        wanted = {o.lower() for o in only}
        stations = [s for s in settings.stations if s.name.lower() in wanted or s.slug in wanted]
        if not stations:
            raise ConfigError(f"Nenhuma rádio corresponde a {only}")
    return stations


def _recognizer_for(station: Station, settings: Settings):
    if station.source == "metadata":
        return None
    if station.recognizer == "audd" and not settings.audd_api_token:
        raise ConfigError(f"{station.name}: recognizer 'audd' precisa de AUDD_API_TOKEN")
    if not ffmpeg_available():
        log.warning("%s: ffmpeg não instalado; o reconhecimento de áudio fica desligado.",
                    station.name)
        return None
    if station.recognizer == "shazam" and not shazam_available():
        log.warning(
            "%s: o Shazam (shazamio) não está instalado, por isso só é usado o título que a "
            "rádio envia no stream. Para reconhecer áudio, instala-o com "
            "'./radio2spotify --with-audio check' (modo local) ou '--install --with-audio' "
            "(Python 3.10+), ou usa recognizer: audd.", station.name)
        return None
    return build_recognizer(station.recognizer, settings.audd_api_token)


# ---------------- comandos ----------------

def cmd_login(args, settings: Settings) -> int:
    from .spotify_client import interactive_login

    if args.token_only:
        # Usado pelo lançador (--env, run): instruções no stderr, só o token no stdout.
        user, refresh_token = interactive_login(out=sys.stderr)
        print(f"\nLogin feito como: {user}.", file=sys.stderr)
        print(refresh_token)
        return 0

    user, refresh_token = interactive_login()
    print(f"\nLogin feito como: {user}.")
    print("\nO token NÃO foi guardado em nenhum ficheiro. Para o definires no terminal,")
    print("sem passar pelo histórico, usa:\n")
    print('   eval "$(radio2spotify --env)"\n')
    print("e cola-o quando for pedido o SPOTIFY_REFRESH_TOKEN:\n")
    print(f"   {refresh_token}\n")
    print("Trata-o como uma palavra-passe: dá acesso às tuas playlists.")
    return 0


def cmd_run(args, settings: Settings) -> int:
    from .worker import StationWorker

    stations = _select(settings, args.station)
    spotify = None
    if not args.no_spotify:
        from .spotify_client import SpotifyPlaylists
        spotify = SpotifyPlaylists()

    history = History(settings.database_path)
    stop = threading.Event()

    def _stop(signum, _frame):
        log.info("Sinal %s recebido, a parar...", signum)
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    workers = [
        StationWorker(s, history, spotify, _recognizer_for(s, settings), stop,
                      dry_run=args.dry_run, workdir=settings.database_path.parent / "tmp")
        for s in stations
    ]

    # Limites: o programa só corre sem fim com --forever.
    max_runs = 1 if args.once else args.runs
    deadline = time.monotonic() + args.minutes * 60 if args.minutes else None

    threads = [threading.Thread(target=w.run, args=(max_runs, deadline), name=w.station.slug,
                                daemon=True)
               for w in workers]
    if args.forever:
        limit = "sem limite (--forever)"
    elif max_runs:
        limit = f"{max_runs} verificação(ões) por rádio"
    else:
        limit = f"{args.minutes} min"
    log.info("radio-to-spotify %s — %d rádio(s), %s%s", __version__, len(threads), limit,
             " [dry-run]" if args.dry_run else "")
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads) and not stop.is_set():
        stop.wait(1)
    for t in threads:
        t.join(timeout=10)
    history.close()
    return 0


def cmd_check(args, settings: Settings) -> int:
    """Verifica cada rádio: stream acessível, título no stream, ffmpeg, Spotify."""
    ok = True
    print(f"ffmpeg: {'sim' if ffmpeg_available() else 'NÃO (só o modo metadata funciona)'}")
    for s in _select(settings, args.station):
        print(f"\n== {s.name}")
        print(f"   stream:   {s.stream_url}")
        print(f"   playlist: {s.playlist or '(nenhuma por omissão)'}   source: {s.source}")
        for prog in s.programs:
            how = []
            if prog.match:
                how.append(f"nome no stream ~ {prog.match!r}")
            if prog.schedule:
                how.append(f"grelha ({len(prog.schedule)} horário(s))")
            extra = " + playlist por omissão" if prog.also_default else ""
            print(f"   programa: {prog.name} -> {prog.playlist}{extra}  [{', '.join(how)}]")
        try:
            # Espera pela publicidade do início da ligação (preroll) e mais um pouco.
            title = read_icy_title(s.stream_url, wait_seconds=s.preroll_seconds + 10)
            if title is None:
                print("   a rádio não envia metadados ICY: só o reconhecimento de áudio funciona")
            elif not title:
                print("   metadados ICY: sim, mas o título está vazio neste momento "
                      "(publicidade, locução ou intervalo)")
            else:
                song = parse_stream_title(title)
                shown = title if len(title) <= 120 else title[:117] + "..."
                print(f"   título no stream: {shown!r}")
                print(f"   -> música: {song}" if song
                      else "   -> não parece uma música (sem artista e título reconhecíveis)")
                stream_prog = stream_program_name(title)
                if stream_prog:
                    print(f"   -> programa no stream: {stream_prog}")
            if s.programs:
                from datetime import datetime
                from .programs import resolve_program
                now = datetime.now()
                if s.timezone:
                    from zoneinfo import ZoneInfo
                    now = datetime.now(ZoneInfo(s.timezone))
                prog, how = resolve_program(
                    s.programs, now, stream_program_name(title) if title else None)
                if prog:
                    print(f"   -> agora: programa {prog.name!r} ({how}) -> {prog.playlist}")
                else:
                    dest = s.playlist or "nenhuma: não seria adicionada"
                    print(f"   -> agora: nenhum programa corresponde -> playlist: {dest}")
        except Exception as exc:
            ok = False
            print(f"   ERRO a ligar ao stream: {exc}")
    print("\nVariáveis de ambiente do Spotify:")
    for var in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "SPOTIFY_REFRESH_TOKEN"):
        print(f"   {var}: {'definida' if os.environ.get(var) else 'EM FALTA'}")
    if not os.environ.get("SPOTIFY_REFRESH_TOKEN"):
        print("   -> gera o SPOTIFY_REFRESH_TOKEN com: radio2spotify login")
    return 0 if ok else 1


def cmd_history(args, settings: Settings) -> int:
    history = History(settings.database_path, readonly=True)
    rows = history.recent_detailed(args.limit, args.station[0] if args.station else None)
    for r in rows:
        program = r["program"] or "-"
        print(f"{r['played_at']}  {r['station']:<22.22}  {program:<24.24}  "
              f"{r['status']:<20}  {r['artist']} - {r['title']}"
              + (f"  -> {r['playlist']}" if args.playlists and r["playlist"] else ""))
    if not rows:
        print("Ainda não há histórico.")
    return 0


def _positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"tem de ser um número inteiro: {value!r}")
    if n < 1:
        raise argparse.ArgumentTypeError("tem de ser pelo menos 1")
    return n


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="radio2spotify",
        description="Ouve rádios, deteta as músicas e adiciona-as a playlists do Spotify.",
    )
    parser.add_argument("-c", "--config", default=None,
                        help="ficheiro de configuração (por omissão: $R2S_CONFIG, ou "
                             "config.yaml na pasta atual, ou na pasta do projeto)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="mais detalhe nos logs: metadados do stream, pesquisa no "
                             "Spotify e motivo de cada decisão")
    parser.add_argument("--version", action="version", version=__version__)
    # -v também é aceite depois do comando (ex.: "run -v").
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS,
                        help="mais detalhe nos logs: metadados do stream, pesquisa no "
                             "Spotify e motivo de cada decisão")
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", parents=[common], help="autorizar o acesso à tua conta Spotify (uma vez)")
    p_login.add_argument("--token-only", action="store_true",
                         help="escrever só o refresh token no stdout (instruções no stderr)")

    p_run = sub.add_parser("run", parents=[common], help="arrancar o serviço")
    p_run.add_argument("-s", "--station", action="append", help="só esta rádio (repetível)")
    limit = p_run.add_mutually_exclusive_group(required=True)
    limit.add_argument("--once", action="store_true",
                       help="uma verificação por rádio e sair (= --runs 1)")
    limit.add_argument("--runs", type=_positive_int, metavar="N",
                       help="N verificações por rádio (uma a cada interval_seconds) e sair")
    limit.add_argument("--minutes", type=_positive_int, metavar="M",
                       help="correr durante M minutos e sair")
    limit.add_argument("--forever", action="store_true",
                       help="correr sem fim, até ser parado (é o que o serviço usa)")
    p_run.add_argument("--dry-run", action="store_true",
                       help="procura no Spotify mas não adiciona nada")
    p_run.add_argument("--no-spotify", action="store_true",
                       help="só deteta e regista as músicas, sem Spotify")

    p_check = sub.add_parser("check", parents=[common], help="testar a configuração e os streams")
    p_check.add_argument("-s", "--station", action="append")

    p_hist = sub.add_parser("history", parents=[common], help="ver as últimas músicas detetadas")
    p_hist.add_argument("-n", "--limit", type=int, default=20)
    p_hist.add_argument("-p", "--playlists", action="store_true",
                        help="mostrar também a playlist de destino")
    p_hist.add_argument("-s", "--station", action="append")

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    try:
        settings = load_settings(args.config or find_config())
        handler = {"login": cmd_login, "run": cmd_run,
                   "check": cmd_check, "history": cmd_history}[args.command]
        return handler(args, settings)
    except (ConfigError, RuntimeError) as exc:
        log.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
