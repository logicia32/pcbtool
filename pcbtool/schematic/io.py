"""schematic.io — 正準 JSON (*.schem.json) の読み書き.

公開API: FORMAT, VERSION, to_dict, from_dict, save, load
依存:     core, schematic.objects(OBJECTS), schematic.sheet
不変条件: top-level オブジェクトは kind で OBJECTS からクラスを引いて復元する。
          新プリミティブが OBJECTS に登録されていれば、このファイルは変更不要。
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ..core import FormatError
from .objects import OBJECTS
from .sheet import Schematic, Sheet

__all__ = ["FORMAT", "VERSION", "to_dict", "from_dict", "save", "load"]

FORMAT = "pcbtool.schematic"
VERSION = 2


def to_dict(sch: Schematic) -> dict:
    return {
        "format": FORMAT, "version": VERSION,
        "unit": sch.unit, "grid": sch.grid,
        "sheet": asdict(sch.sheet),
        "objects": [o.to_dict() for o in sch.objects],
    }


def from_dict(d: dict) -> Schematic:
    if d.get("format") != FORMAT:
        raise FormatError(f"未対応フォーマット: {d.get('format')!r}")
    sh = d.get("sheet", {})
    sch = Schematic(sheet=Sheet(**sh) if sh else Sheet(),
                    grid=d.get("grid"), unit=d.get("unit", "mil"))
    if sch.grid is None:
        sch.grid = Schematic().grid
    for od in d.get("objects", []):
        cls = OBJECTS.get(od["kind"])
        sch.objects.append(cls.from_dict(od))
    return sch


def save(sch: Schematic, path) -> None:
    Path(path).write_text(json.dumps(to_dict(sch), indent=2, ensure_ascii=False),
                          encoding="utf-8")


def load(path) -> Schematic:
    return from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
