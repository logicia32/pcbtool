"""mfg — 製造出力（core + pcb + schematic に依存）。

Gerber(RS-274X) / Excellon NC ドリル / Pick&Place / BOM / Fab ZIP を生成する。
公開窓口。内部実装ファイルへ外部から直接 import しないこと。
"""
from .gerber import layer_gerber, write_layer_gerber, export_gerber
from .drill import excellon, export_drill
from .placement import pick_and_place, export_pick_and_place
from .bom import bom_rows, bom_csv, bom_text
from .fab import FAB_FILENAMES, export_fab, fab_zip

__all__ = [
    "layer_gerber", "write_layer_gerber", "export_gerber",
    "excellon", "export_drill",
    "pick_and_place", "export_pick_and_place",
    "bom_rows", "bom_csv", "bom_text",
    "FAB_FILENAMES", "export_fab", "fab_zip",
]
