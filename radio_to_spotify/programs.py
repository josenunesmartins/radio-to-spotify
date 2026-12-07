"""Programas de uma rádio: a que programa pertence uma música e para que playlist vai.

Cada programa é identificado pelo nome que a rádio envia no stream (`match`), pela
grelha (`schedule`), ou pelas duas coisas (basta uma corresponder). Os programas são
avaliados pela ordem em que aparecem na configuração; ganha o primeiro que corresponda.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Optional


class ProgramConfigError(ValueError):
    """Erro na configuração de um programa."""


# Dias da semana: inglês e português, com ou sem acentos (0 = segunda-feira).
_DAYS = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
    "seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "dom": 6,
}
_ALL_DAYS = {"all", "daily", "todos", "*"}
_DAY_GROUPS = {"weekdays": [0, 1, 2, 3, 4], "uteis": [0, 1, 2, 3, 4],
               "weekend": [5, 6], "fimdesemana": [5, 6]}


def strip_accents(text: str) -> str:
    """Tira os acentos (mantém a pontuação, para não estragar expressões regulares)."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _parse_day(value: Any) -> list[int]:
    key = re.sub(r"[^a-z*]", "", strip_accents(str(value)).lower())
    if key in _ALL_DAYS:
        return list(range(7))
    if key in _DAY_GROUPS:
        return _DAY_GROUPS[key]
    if key[:3] in _DAYS:
        return [_DAYS[key[:3]]]
    raise ProgramConfigError(f"dia desconhecido: {value!r} (usa mon..sun ou seg..dom)")


def _parse_hhmm(value: str) -> time:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", value.strip())
    if not m:
        raise ProgramConfigError(f"hora inválida: {value!r} (usa HH:MM)")
    h, mi = int(m.group(1)), int(m.group(2))
    if h == 24 and mi == 0:
        return time(0, 0)
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ProgramConfigError(f"hora inválida: {value!r}")
    return time(h, mi)


@dataclass(frozen=True)
class ScheduleSlot:
    """Um intervalo da grelha: dias + 'HH:MM-HH:MM'. Se o fim for antes do início
    (ex.: 23:00-01:00), o intervalo passa a meia-noite e pertence ao dia em que começa."""

    days: tuple[int, ...]
    start: time
    end: time

    @classmethod
    def parse(cls, raw: Any) -> "ScheduleSlot":
        if not isinstance(raw, dict) or "hours" not in raw:
            raise ProgramConfigError(f"cada entrada de schedule precisa de 'hours': {raw!r}")
        days_raw = raw.get("days", "all")
        days_list = days_raw if isinstance(days_raw, list) else [days_raw]
        days: list[int] = []
        for d in days_list:
            days.extend(_parse_day(d))
        parts = str(raw["hours"]).split("-")
        if len(parts) != 2:
            raise ProgramConfigError(f"hours deve ser 'HH:MM-HH:MM': {raw['hours']!r}")
        start, end = _parse_hhmm(parts[0]), _parse_hhmm(parts[1])
        if start == end:
            raise ProgramConfigError(f"intervalo vazio: {raw['hours']!r}")
        return cls(tuple(sorted(set(days))), start, end)

    def covers(self, now: datetime) -> bool:
        t = now.time()
        if self.start < self.end:
            return now.weekday() in self.days and self.start <= t < self.end
        # Passa a meia-noite: parte da noite do próprio dia, ou madrugada do dia seguinte.
        if now.weekday() in self.days and t >= self.start:
            return True
        yesterday = (now - timedelta(days=1)).weekday()
        return yesterday in self.days and t < self.end


@dataclass
class Program:
    name: str
    playlist: str
    match: Optional[str] = None
    schedule: list[ScheduleSlot] = field(default_factory=list)
    also_default: bool = False
    _regex: Optional[re.Pattern] = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.match:
            try:
                self._regex = re.compile(strip_accents(self.match), re.IGNORECASE)
            except re.error as exc:
                raise ProgramConfigError(f"programa {self.name!r}: match inválido: {exc}") from exc

    def matches_name(self, stream_program: Optional[str]) -> bool:
        return bool(self._regex and stream_program
                    and self._regex.search(strip_accents(stream_program)))

    def in_schedule(self, now: datetime) -> bool:
        return any(slot.covers(now) for slot in self.schedule)


_PROGRAM_FIELDS = {"name", "playlist", "match", "schedule", "also_default"}


def parse_programs(raw: Any, station: str) -> list[Program]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ProgramConfigError(f"{station}: 'programs' tem de ser uma lista")
    programs = []
    for item in raw:
        if not isinstance(item, dict):
            raise ProgramConfigError(f"{station}: cada programa tem de ser um bloco com campos")
        unknown = set(item) - _PROGRAM_FIELDS
        if unknown:
            raise ProgramConfigError(
                f"{station}: campos desconhecidos no programa {item.get('name')!r}: "
                f"{sorted(unknown)}")
        name = item.get("name")
        if not name:
            raise ProgramConfigError(f"{station}: há um programa sem 'name'")
        if not item.get("playlist"):
            raise ProgramConfigError(f"{station}: o programa {name!r} não tem 'playlist'")
        if not item.get("match") and not item.get("schedule"):
            raise ProgramConfigError(
                f"{station}: o programa {name!r} precisa de 'match' (nome no stream) "
                "e/ou 'schedule' (grelha)")
        sched_raw = item.get("schedule") or []
        if not isinstance(sched_raw, list):
            sched_raw = [sched_raw]
        try:
            schedule = [ScheduleSlot.parse(s) for s in sched_raw]
        except ProgramConfigError as exc:
            raise ProgramConfigError(f"{station}: programa {name!r}: {exc}") from exc
        programs.append(Program(name=str(name), playlist=str(item["playlist"]),
                                match=item.get("match"), schedule=schedule,
                                also_default=bool(item.get("also_default", False))))
    names = [p.name for p in programs]
    if len(names) != len(set(names)):
        raise ProgramConfigError(f"{station}: há programas com o mesmo nome")
    return programs


def resolve_program(programs: list[Program], now: datetime,
                    stream_program: Optional[str]) -> tuple[Optional[Program], str]:
    """Devolve (programa, como_foi_identificado); (None, "") se nenhum corresponder."""
    for p in programs:
        if p.matches_name(stream_program):
            return p, f"nome no stream {stream_program!r}"
        if p.in_schedule(now):
            return p, "grelha"
    return None, ""
