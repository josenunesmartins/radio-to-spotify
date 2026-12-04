"""Leitura da configuração (YAML + variáveis de ambiente)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

VALID_SOURCES = {"auto", "metadata", "audio"}
VALID_RECOGNIZERS = {"shazam", "audd"}


class ConfigError(ValueError):
    """Erro na configuração."""


@dataclass
class Station:
    name: str
    stream_url: str
    playlist: str
    interval_seconds: int = 60
    source: str = "auto"
    sample_seconds: int = 12
    recognizer: str = "shazam"
    min_match_score: float = 0.6
    skip_if_in_playlist: bool = True
    ignore_patterns: list[str] = field(default_factory=list)
    enabled: bool = True

    @property
    def slug(self) -> str:
        s = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")
        return s or "station"


@dataclass
class Settings:
    stations: list[Station]
    database_path: Path
    spotify_cache_path: Path
    audd_api_token: str | None


def load_dotenv(path: Path) -> None:
    """Carrega um ficheiro .env simples (CHAVE=valor) sem sobrepor o ambiente."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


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
    for required in ("name", "stream_url", "playlist"):
        if not merged.get(required):
            raise ConfigError(f"Falta o campo '{required}' numa rádio: {raw}")
    station = Station(**merged)
    if station.source not in VALID_SOURCES:
        raise ConfigError(f"{station.name}: source deve ser um de {sorted(VALID_SOURCES)}")
    if station.recognizer not in VALID_RECOGNIZERS:
        raise ConfigError(f"{station.name}: recognizer deve ser um de {sorted(VALID_RECOGNIZERS)}")
    if station.interval_seconds < 15:
        raise ConfigError(f"{station.name}: interval_seconds deve ser pelo menos 15")
    for pattern in station.ignore_patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{station.name}: padrão inválido {pattern!r}: {exc}") from exc
    return station


def load_settings(config_path: str | Path) -> Settings:
    config_path = Path(config_path)
    load_dotenv(config_path.parent / ".env")
    load_dotenv(Path.cwd() / ".env")

    if not config_path.exists():
        raise ConfigError(
            f"Não encontrei {config_path}. Copia config.example.yaml para config.yaml."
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

    data_dir = Path(os.environ.get("R2S_DATA_DIR", config_path.parent / "data"))
    return Settings(
        stations=stations,
        database_path=data_dir / "history.sqlite3",
        spotify_cache_path=Path(
            os.environ.get("SPOTIFY_CACHE_PATH", data_dir / "spotify-token.json")
        ),
        audd_api_token=os.environ.get("AUDD_API_TOKEN") or None,
    )
