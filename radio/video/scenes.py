"""Esquema de escenas del video semanal: el contrato entre el Editor y el Montaje."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Literal

Kind = Literal["titular", "cifra", "grafico", "tarjeta", "porcentaje", "linea", "cierre"]
KINDS = ("titular", "cifra", "grafico", "tarjeta", "porcentaje", "linea", "cierre")
MAX_ON_SCREEN = 90
MIN_WORDS = 350
MAX_WORDS = 1200
MAX_SHORT_WORDS = 230
_FENCE_RE = re.compile(r"^\s*```\w*\s*|\s*```\s*$")
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
MAX_VALUE = 10
MAX_SOURCE = 80
MAX_CHART_LABEL = 30
MAX_WHEN = 16
MAX_HITO = 60


class SceneError(ValueError):
    """El guion de escenas no cumple el esquema."""


@dataclass
class Scene:
    id: str
    kind: Kind
    narration: str
    on_screen: str
    source: str | None = None
    value: str | None = None
    chart: list[tuple[str, float]] | None = None
    timeline: list[tuple[str, str]] | None = None
    short: bool = False


@dataclass
class SceneScript:
    title: str
    scenes: list[Scene]


def _words(text: str) -> int:
    return len(text.split())


def _parse_scene(d: dict, i: int) -> Scene:
    if not isinstance(d, dict):
        raise SceneError(f"escena {i}: debe ser un objeto")
    sid = str(d.get("id") or f"s{i}")
    if not _ID_RE.fullmatch(sid):
        raise SceneError(f"escena {i}: id inválido {sid!r} (solo letras, dígitos, _ y -; máximo 32)")
    kind = d.get("kind")
    if kind not in KINDS:
        raise SceneError(f"{sid}: kind inválido {kind!r} (use {', '.join(KINDS)})")
    narration = str(d.get("narration") or "").strip()
    if not narration:
        raise SceneError(f"{sid}: narration vacía")
    on_screen = str(d.get("on_screen") or "").strip()
    if len(on_screen) > MAX_ON_SCREEN:
        raise SceneError(f"{sid}: on_screen de {len(on_screen)} caracteres (máximo {MAX_ON_SCREEN})")
    value = d.get("value")
    value = None if value is None or value == "" else str(value)
    chart = timeline = None
    if kind == "cifra" and (not value or not any(c.isdigit() for c in value)
                            or len(value) > MAX_VALUE):
        raise SceneError(f"{sid}: value de cifra debe tener al menos un dígito y "
                         f"máximo {MAX_VALUE} caracteres")
    if kind == "porcentaje":
        try:
            ok = value is not None and 0 <= float(value.replace(",", ".")) <= 100
        except ValueError:
            ok = False
        if not ok:
            raise SceneError(f"{sid}: value de porcentaje debe ser un número entre 0 y 100")
    if kind == "grafico":
        try:
            chart = [(str(c["label"]), float(c["value"])) for c in (d.get("chart") or [])]
        except (KeyError, TypeError, ValueError):
            raise SceneError(f"{sid}: chart mal formado (use [{{label, value}}])") from None
        if not 2 <= len(chart) <= 6 or any(not math.isfinite(v) or v <= 0 for _, v in chart):
            raise SceneError(f"{sid}: chart necesita de 2 a 6 puntos con valores finitos > 0")
        if any(len(label) > MAX_CHART_LABEL for label, _ in chart):
            raise SceneError(f"{sid}: chart con etiqueta de más de {MAX_CHART_LABEL} caracteres")
    if kind == "linea":
        try:
            timeline = [(str(t["when"]), str(t["label"])) for t in (d.get("timeline") or [])]
        except (KeyError, TypeError):
            raise SceneError(f"{sid}: timeline mal formado (use [{{when, label}}])") from None
        if not 2 <= len(timeline) <= 4:
            raise SceneError(f"{sid}: timeline necesita de 2 a 4 hitos")
        if any(len(w) > MAX_WHEN or len(lb) > MAX_HITO for w, lb in timeline):
            raise SceneError(f"{sid}: timeline con 'when' > {MAX_WHEN} o 'label' > {MAX_HITO} caracteres")
    source = d.get("source")
    if source and len(str(source)) > MAX_SOURCE:
        raise SceneError(f"{sid}: source de más de {MAX_SOURCE} caracteres")
    return Scene(id=sid, kind=kind, narration=narration, on_screen=on_screen,
                 source=str(source) if source else None, value=value, chart=chart,
                 timeline=timeline, short=bool(d.get("short")))


def _shorten(text: str, n: int) -> str:
    text = text.strip()
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0].rstrip(" ,.;:")
    return (cut or text[: n - 1]) + "…"


def repair_scenes(raw: list) -> tuple[list, list[str]]:
    """Corrige fallos menores de una escena sin descartar el guion completo.

    El modelo a veces deja una escena sin narración, pone en una ``cifra`` un valor largo
    (p. ej. "US$81 mil millones") o un gráfico mal formado. Antes eso tumbaba el video de la
    semana entera; ahora la escena se degrada a ``tarjeta`` (texto en pantalla) o se elimina.
    No toca cifras ni narración: el chequeo de cifras y el resto del esquema siguen igual.
    """
    out, notes = [], []
    for i, d in enumerate(raw, 1):
        if not isinstance(d, dict):
            out.append(d)
            continue
        d = dict(d)
        sid = str(d.get("id") or f"s{i}")
        if not str(d.get("narration") or "").strip() and d.get("kind") != "cierre":
            notes.append(f"{sid}: sin narración, se elimina")
            continue
        try:
            _parse_scene(d, i)
        except SceneError as exc:
            kind = d.get("kind")
            if kind in ("cifra", "porcentaje", "grafico", "linea"):
                if kind in ("cifra", "porcentaje") and d.get("value") and str(d["value"]) not in str(d.get("on_screen") or ""):
                    d["on_screen"] = f"{d['value']} · {d.get('on_screen') or ''}".strip(" ·")
                d.update(kind="tarjeta", value=None, chart=None, timeline=None)
                notes.append(f"{exc} → se muestra como tarjeta")
        if len(str(d.get("on_screen") or "")) > MAX_ON_SCREEN:
            d["on_screen"] = _shorten(str(d["on_screen"]), MAX_ON_SCREEN)
            notes.append(f"{sid}: on_screen recortado")
        if d.get("source") and len(str(d["source"])) > MAX_SOURCE:
            d["source"] = _shorten(str(d["source"]), MAX_SOURCE)
            notes.append(f"{sid}: source recortado")
        out.append(d)
    return out, notes


def short_scenes(script: SceneScript) -> list[Scene]:
    """Escenas marcadas ``short`` (en orden) más el cierre, que siempre va."""
    return [s for s in script.scenes if s.short or s.kind == "cierre"]


def parse_scene_script(raw: str, repair: bool = False, notes: list[str] | None = None) -> SceneScript:
    """Valida el guion. Con ``repair=True`` corrige antes los fallos menores (ver repair_scenes)
    y anota en ``notes`` lo corregido."""
    try:
        data = json.loads(_FENCE_RE.sub("", raw.strip()))
    except json.JSONDecodeError as exc:
        raise SceneError(f"JSON inválido: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise SceneError("el JSON debe tener 'title' y una lista 'scenes'")
    if repair:
        data["scenes"], fixed = repair_scenes(data["scenes"])
        if notes is not None:
            notes.extend(fixed)
    scenes = [_parse_scene(d, i) for i, d in enumerate(data["scenes"], 1)]
    ids = [s.id for s in scenes]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise SceneError("ids duplicados: " + ", ".join(dup))
    script = SceneScript(title=str(data.get("title") or "").strip(), scenes=scenes)
    if not scenes or scenes[-1].kind != "cierre":
        raise SceneError("la última escena debe ser de tipo cierre")
    if not any(s.short for s in scenes):
        raise SceneError("marca al menos una escena con short: true")
    total = sum(_words(s.narration) for s in scenes)
    if not MIN_WORDS <= total <= MAX_WORDS:
        raise SceneError(f"narración de {total} palabras (debe estar entre {MIN_WORDS} y {MAX_WORDS})")
    short_words = sum(_words(s.narration) for s in short_scenes(script))
    if short_words > MAX_SHORT_WORDS:
        raise SceneError(f"las escenas short suman {short_words} palabras (máximo {MAX_SHORT_WORDS})")
    return script


def scene_texts(script: SceneScript) -> str:
    """Todo el texto visible u hablado de las escenas (lo que revisa el chequeo de cifras)."""
    parts: list[str] = []
    for s in script.scenes:
        parts += [s.narration, s.on_screen, s.value or ""]
        parts += [f"{label} {v:g}" for label, v in (s.chart or [])]
        parts += [f"{when} {label}" for when, label in (s.timeline or [])]
    return "\n".join(p for p in parts if p)
