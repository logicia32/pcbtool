"""gui.colors — レイヤ/要素の表示色（EDA慣習を参考）.

公開API: layer_color, NET_HILITE, RATSNEST, OUTLINE, HOLE, BG, GRID
依存:     pcb.layers(LayerType), 外部: PySide6.QtGui.QColor
不変条件: 色は表示専用。レイヤは name で引き、未知なら type 既定→灰にフォールバック。
"""
from __future__ import annotations

from PySide6.QtGui import QColor

from ..pcb import LayerType

__all__ = ["layer_color", "NET_HILITE", "RATSNEST", "OUTLINE", "HOLE", "BG", "GRID"]

BG       = QColor("#10131a")     # 背景（ダーク）
GRID     = QColor("#1d2330")
HOLE     = QColor("#05070b")     # ドリル穴（背景より暗く）
OUTLINE  = QColor("#d9d24a")     # 基板外形
RATSNEST = QColor("#2fd6d6")     # 未配線（ラッツネスト）
NET_HILITE = QColor("#ffffff")   # ネット強調

# レイヤ名 → 色（よくある2層基板の慣習色）
_BY_NAME = {
    "top":          QColor("#d24a4a"),   # 表銅箔=赤
    "bottom":       QColor("#4a7fd2"),   # 裏銅箔=青
    "top_silk":     QColor("#e8e8e8"),
    "bottom_silk":  QColor("#9aa0aa"),
    "top_mask":     QColor(60, 160, 90, 70),
    "bottom_mask":  QColor(60, 120, 160, 70),
    "top_paste":    QColor(170, 170, 170, 70),
    "bottom_paste": QColor(140, 140, 140, 70),
    "keepout":      QColor(200, 80, 80, 60),
    # Mechanical layers (製造指示): 互いに識別しやすい色で配色.
    "mech1":        QColor("#e5c542"),   # mech1: 外形補助 = 山吹色
    "mech2":        QColor("#56c0d8"),   # mech2: V カット = 水色
    "mech3":        QColor("#c478d8"),   # mech3: その他指示 = 薄紫
    "multi":        QColor("#d9a300"),   # THT パッド（全層貫通）=金
}

# 内層 copper の巡回色（inner1, inner2, ...）
_INNER = [QColor("#4ad27f"), QColor("#d2a04a"), QColor("#a04ad2"), QColor("#4ad2c0")]

_BY_TYPE = {
    LayerType.COPPER: QColor("#c08040"),
    LayerType.SILK:   QColor("#e0e0e0"),
    LayerType.MASK:   QColor(80, 140, 100, 70),
    LayerType.PASTE:  QColor(160, 160, 160, 70),
    LayerType.KEEPOUT: QColor(200, 80, 80, 60),
    LayerType.MULTI:  QColor("#d9a300"),
    LayerType.MECHANICAL: QColor("#b0b0b0"),
    LayerType.DRILL:  QColor("#202020"),
}


def layer_color(name: str, ltype: LayerType | None = None) -> QColor:
    c = _BY_NAME.get(name)
    if c is not None:
        return QColor(c)
    if name.startswith("inner"):
        try:
            return QColor(_INNER[(int(name[5:]) - 1) % len(_INNER)])
        except ValueError:
            pass
    if ltype is not None:
        return QColor(_BY_TYPE.get(ltype, QColor("#808080")))
    return QColor("#808080")
