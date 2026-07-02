"""基板 (Board) プロパティ編集ダイアログ.

Protel99SE の Document Options 相当の最小版:
- 外形 (Outline) の描画線幅
- 表示グリッド (fine / coarse) の間隔と スタイル (Lines / Dots)
- スナップグリッドはツールバーで操作するためここには出さない

公開API: BoardPropsDialog(board, parent, unit) → exec() / values()
ロジックは Qt 依存 (フォーム UI のみ)。値は nm の int で受渡し。
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QFormLayout, QDoubleSpinBox, QVBoxLayout, QHBoxLayout, QLabel,
    QDialogButtonBox, QComboBox, QGroupBox,
)

from ..core import to_internal, from_internal

__all__ = ["BoardPropsDialog"]

_UNITS = ("mm", "mil")
_STYLES = ("lines", "dots")


class BoardPropsDialog(QDialog):
    def __init__(self, board, parent=None, unit: str = "mm"):
        super().__init__(parent)
        self.setWindowTitle("Board Properties")
        self._unit = unit if unit in _UNITS else "mm"
        # ダイアログは Board を直接書き換えない (値だけ受渡し).
        self._values = {
            "outline_width": int(getattr(board, "outline_width", 0) or 0),
            "visible_grid_fine": int(getattr(board, "visible_grid_fine", 0) or 0),
            "visible_grid_coarse": int(getattr(board, "visible_grid_coarse", 0) or 0),
            "grid_style": getattr(board, "grid_style", "lines"),
        }
        self._build_ui()
        self._fill_from_state()

    # ---------- 公開 ----------
    def values(self):
        return dict(self._values)

    # ---------- UI ----------
    def _build_ui(self):
        v = QVBoxLayout(self)

        # 単位
        top = QHBoxLayout()
        top.addWidget(QLabel("Unit:"))
        self._unit_box = QComboBox()
        for u in _UNITS:
            self._unit_box.addItem(u)
        self._unit_box.setCurrentText(self._unit)
        self._unit_box.currentTextChanged.connect(self._on_unit_changed)
        top.addWidget(self._unit_box)
        top.addStretch(1)
        v.addLayout(top)

        # 外形
        gb_o = QGroupBox("Board Outline")
        fo = QFormLayout(gb_o)
        self._w = self._mk_spin(minimum=0.0)
        fo.addRow("Line width:", self._w)
        v.addWidget(gb_o)

        # 表示グリッド
        gb_g = QGroupBox("Visible Grid")
        fg = QFormLayout(gb_g)
        self._gf = self._mk_spin(minimum=0.0)
        self._gc = self._mk_spin(minimum=0.0)
        self._gs = QComboBox()
        for s in _STYLES:
            self._gs.addItem(s)
        fg.addRow("Fine:", self._gf)
        fg.addRow("Coarse:", self._gc)
        fg.addRow("Style:", self._gs)
        v.addWidget(gb_g)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._commit_and_accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _mk_spin(self, minimum: float = 0.0):
        sp = QDoubleSpinBox()
        sp.setRange(minimum, 1e9)
        sp.setDecimals(4)
        sp.setSingleStep(0.1)
        return sp

    def _fill_from_state(self):
        u = self._unit
        widgets = (self._w, self._gf, self._gc, self._gs)
        for x in widgets:
            x.blockSignals(True)
        self._w.setValue(from_internal(self._values["outline_width"], u))
        self._gf.setValue(from_internal(self._values["visible_grid_fine"], u))
        self._gc.setValue(from_internal(self._values["visible_grid_coarse"], u))
        self._gs.setCurrentText(self._values["grid_style"])
        for x in widgets:
            x.blockSignals(False)

    def _commit_and_accept(self):
        u = self._unit
        self._values["outline_width"] = int(to_internal(self._w.value(), u))
        self._values["visible_grid_fine"] = int(to_internal(self._gf.value(), u))
        self._values["visible_grid_coarse"] = int(to_internal(self._gc.value(), u))
        self._values["grid_style"] = self._gs.currentText()
        self.accept()

    def _on_unit_changed(self, new_unit: str):
        if new_unit not in _UNITS:
            return
        # 単位だけ切替: 表示値を変換 (内部値は同じ).
        self._unit = new_unit
        self._fill_from_state()
