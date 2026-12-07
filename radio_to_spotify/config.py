"""Leitura da configuração (YAML + variáveis de ambiente)."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .programs import Program, ProgramConfigError, parse_programs

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

VALID_SOURCES = {"auto", "metadata", "audio"}
VALID_RECOGNIZERS = {"shazam", "audd"}


class ConfigError(ValueError):
    """Erro na configuração."""


@dataclass
class Station:
    name: str
    stream_url: str
    # Playlist por omissão: recebe o que não pertence a nenhum programa. Se não
    # existir, essas músicas não são adicionadas (ficam só no histórico).
    playlist: Optional[str] = None
    programs: list[Program] = field(default_factory=list)
    timezone: Optional[str] = None  # para a grelha; por omissão, a hora do sistema
    interval_seconds: int = 120
    source: str = "auto"
    sample_seconds: int = 12
    # Segundos de publicidade que a rádio põe no início de cada ligação: esse áudio
    # é ignorado no reconhecimento (e os títulos chegam depois dele).
    preroll_seconds: int = 0
    recognizer: str = "shazam"
    min_match_score: float = 0.6
    skip_if_in_playlist: bool = True
    ignore_patterns: list[str] = field(default_factory=list)
    enabled: bool = True

    @property
    def slug(self) -> str:
        plain = unicodedata.normalize("NFKD", self.name)
        plain = "".join(c for c in plain if not unicodedata.combining(c))
        s = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
        return s or "station"


@dataclass
class Settings:
    stations: list[Station]
    database_path: Path
    audd_api_token: str | None


PROJECT_DIR = Path(__file__).resolve().parent.parent


def find_config() -> Path:
    """Encontra o config.yaml, seja qual for a pasta de onde o programa é chamado.

    Ordem: variável R2S_CONFIG, ./config.yaml (pasta atual), config.yaml na pasta
    onde o projeto está instalado.
    """
    env = os.environ.get("R2S_CONFIG")
    if env:
        return Path(env).expanduser()
    local = Path.cwd() / "config.yaml"
    if local.exists():
        return local
    return PROJECT_DIR / "config.yaml"


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


def _build_station(raw: dict[str, Any], defaults: dict[str, Any]) -> Station:
    merged: dict[str, Any] = {**defaults, **raw}
    # Os padrões a ignorar somam-se (globais + da rádio) em vez de se substituírem.
    merged["ignore_patterns"] = list(defaults.get("ignore_patterns") or []) + list(
        raw.get("ignore_patterns") or []
    )
    known = set(Station.__dataclass_fields__)
    unknown = set(merged) - known
    if unknown:
        raise ConfigError(f"Campos desconhecidos na rádio {raw.get('name')!r}: {sorted(unknown)}")
    for required in ("name", "stream_url"):
        if not merged.get(required):
            raise ConfigError(f"Falta o campo '{required}' numa rádio: {raw}")
    # Os programas são só da própria rádio (não vêm de defaults).
    merged.pop("programs", None)
    try:
        merged["programs"] = parse_programs(raw.get("programs"), str(merged["name"]))
    except ProgramConfigError as exc:
        raise ConfigError(str(exc)) from exc
    if not merged.get("playlist") and not merged["programs"]:
        raise ConfigError(
            f"{merged['name']}: indica uma 'playlist' (por omissão) e/ou 'programs'.")
    if merged.get("timezone"):
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(merged["timezone"])
        except Exception as exc:
            raise ConfigError(f"{merged['name']}: timezone inválida "
                              f"{merged['timezone']!r}: {exc}") from exc
    station = Station(**merged)
    if station.source not in VALID_SOURCES:
        raise ConfigError(f"{station.name}: source deve ser um de {sorted(VALID_SOURCES)}")
    if station.recognizer not in VALID_RECOGNIZERS:
        raise ConfigError(f"{station.name}: recognizer deve ser um de {sorted(VALID_RECOGNIZERS)}")
    if station.preroll_seconds < 0:
        raise ConfigError(f"{station.name}: preroll_seconds não pode ser negativo")
    if station.interval_seconds < 15:
        raise ConfigError(f"{station.name}: interval_seconds deve ser pelo menos 15")
    for pattern in station.ignore_patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{station.name}: padrão inválido {pattern!r}: {exc}") from exc
    return station


def load_settings(config_path: str | Path) -> Settings:
    # Segredos (Spotify, AudD) vêm só de variáveis de ambiente; nunca de ficheiros.
    config_path = Path(config_path).expanduser().resolve()
    if not config_path.exists():
        raise ConfigError(
            f"Não encontrei {config_path}. Na pasta do projeto, copia "
            "config.example.yaml para config.yaml (ou indica outro com -c / R2S_CONFIG)."
        )
    data = _expand_env(yaml.safe_load(config_path.read_text(encoding="utf-8")) or {})
    defaults = data.get("defaults") or {}
    raw_stations = data.get("stations") or []
    if not raw_stations:
        raise ConfigError("A configuração não tem nenhuma rádio em 'stations'.")

    stations = [_build_station(s, defaults) for s in raw_stations]
    names = [s.name for s in stations]
    if len(names) != len(set(names)):
        raise ConfigError("Há rádios com o mesmo nome; os nomes têm de ser únicos.")

    # O histórico fica ao lado do config.yaml, não na pasta de onde se chama o programa.
    data_dir = Path(os.environ.get("R2S_DATA_DIR", config_path.parent / "data")).expanduser()
    return Settings(
        stations=stations,
        database_path=data_dir / "history.sqlite3",
        audd_api_token=os.environ.get("AUDD_API_TOKEN") or None,
    )
