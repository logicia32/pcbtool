"""外形/Polygon の辺をダブルクリック → P1 / P2 / 長さ を編集するダイアログ.

使い方:
    dlg = EdgeDimDialog(p1, p2, parent=parent, unit="mm")
    if dlg.exec() == QDialog.Accepted:
        new_p1, new_p2 = dlg.values()   # nm (int) のタプル

数値ロジック (長さ → 終点計算など) は edge_dim.py に置いてあり、ここはその
UI ラッパー。表示単位を mm/mil で切り替え、内部は nm のまま保持する。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QDoubleSpinBox, QHBoxLayout, QLabel,
    QDialogButtonBox, QComboBox, QWidget, QVBoxLayout,
)

from ..core import to_internal, from_internal
from .edge_dim import edge_length, set_edge_length

__all__ = ["EdgeDimDialog"]


_UNITS = ("mm", "mil")


class EdgeDimDialog(QDialog):
    def __init__(self, p1, p2, parent=None, unit: str = "mm"):
        super().__init__(parent)
        self.setWindowTitle("Edge Dimension")
        self._p1_nm = (int(p1[0]), int(p1[1]))
        self._p2_nm = (int(p2[0]), int(p2[1]))
        self._unit = unit if unit in _UNITS else "mm"
        self._build_ui()
        self._fill_from_state(self._p1_nm, self._p2_nm)

    # ----------- 公開 API ----------
    def values(self):
        """OK 時の (P1, P2) を nm タプルで返す."""
        return self._p1_nm, self._p2_nm

    # ----------- 内部 ----------
    def _build_ui(self):
        v = QVBoxLayout(self)
        # 単位切替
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

        form = QFormLayout()
        self._x1 = self._mk_spin(); self._y1 = self._mk_spin()
        self._x2 = self._mk_spin(); self._y2 = self._mk_spin()
        self._len = self._mk_spin(minimum=0.0)
        # 端点とエッジ長は相互依存。値変更時に他を再計算する。
        self._x1.editingFinished.connect(self._on_endpoint_changed)
        self._y1.editingFinished.connect(self._on_endpoint_changed)
        self._x2.editingFinished.connect(self._on_endpoint_changed)
        self._y2.editingFinished.connect(self._on_endpoint_changed)
        self._len.editingFinished.connect(self._on_length_changed)
        form.addRow("P1.x:", self._x1)
        form.addRow("P1.y:", self._y1)
        form.addRow("P2.x:", self._x2)
        form.addRow("P2.y:", self._y2)
        form.addRow("Length:", self._len)
        v.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _mk_spin(self, minimum: float = -1e9):
        sp = QDoubleSpinBox()
        sp.setRange(minimum, 1e9)
        sp.setDecimals(4)
        sp.setSingleStep(0.1)
        return sp

    def _fill_from_state(self, p1_nm, p2_nm):
        """nm の (p1, p2) を表示単位に変換して spinbox に書き込む (シグナル抑止)."""
        widgets = (self._x1, self._y1, self._x2, self._y2, self._len)
        for w in widgets:
            w.blockSignals(True)
        u = self._unit
        self._x1.setValue(from_internal(p1_nm[0], u))
        self._y1.setValue(from_internal(p1_nm[1], u))
        self._x2.setValue(from_internal(p2_nm[0], u))
        self._y2.setValue(from_internal(p2_nm[1], u))
        self._len.setValue(from_internal(
            edge_length(p1_nm, p2_nm), u))
        for w in widgets:
            w.blockSignals(False)

    def _read_endpoints_nm(self):
        u = self._unit
        p1 = (int(to_internal(self._x1.value(), u)),
              int(to_internal(self._y1.value(), u)))
        p2 = (int(to_internal(self._x2.value(), u)),
              int(to_internal(self._y2.value(), u)))
        return p1, p2

    def _on_endpoint_changed(self):
        p1, p2 = self._read_endpoints_nm()
        self._p1_nm, self._p2_nm = p1, p2
        # 長さフィールドだけ書き換え
        self._len.blockSignals(True)
        self._len.setValue(from_internal(edge_length(p1, p2), self._unit))
        self._len.blockSignals(False)

    def _on_length_changed(self):
        u = self._unit
        new_len_nm = to_internal(self._len.value(), u)
        p1, p2 = self._read_endpoints_nm()
        p1n, p2n = set_edge_length(p1, p2, new_len_nm)
        self._p1_nm, self._p2_nm = p1n, p2n
        # 端点だけ書き換え (P2 が動いた)
        self._x2.blockSignals(True); self._y2.blockSignals(True)
        self._x2.setValue(from_internal(p2n[0], u))
        self._y2.setValue(from_internal(p2n[1], u))
        self._x2.blockSignals(False); self._y2.blockSignals(False)

    def _on_unit_changed(self, new_unit: str):
        if new_unit not in _UNITS:
            return
        self._unit = new_unit
        self._fill_from_state(self._p1_nm, self._p2_nm)
