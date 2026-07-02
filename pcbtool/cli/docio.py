"""cli.docio — ドキュメント形式の自動判別ロード/セーブ.

公開API: Document, load_doc
依存:     core, schematic.io, pcb.io
不変条件: JSON の format タグで回路図/基板を判別し、対応する io にディスパッチする。
          編集コマンドは Document 経由でドメイン非依存に objects を操作できる。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..core import FormatError
from ..schematic import io as sch_io
from ..pcb import io as pcb_io

__all__ = ["Document", "load_doc"]


@dataclass
class Document:
    kind: str            # "schematic" | "pcb"
    obj: object          # Schematic | Board
    _path: str

    @property
    def objects(self) -> list:
        return self.obj.objects

    def component(self, designator: str):
        return self.obj.component(designator)

    def save(self) -> None:
        if self.kind == "schematic":
            sch_io.save(self.obj, self._path)
        else:
            pcb_io.save(self.obj, self._path)


def load_doc(path) -> Document:
    fmt = json.loads(Path(path).read_text(encoding="utf-8")).get("format")
    if fmt == sch_io.FORMAT:
        return Document("schematic", sch_io.load(path), str(path))
    if fmt == pcb_io.FORMAT:
        return Document("pcb", pcb_io.load(path), str(path))
    raise FormatError(f"未対応のドキュメント形式: {fmt!r}")
