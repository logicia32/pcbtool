"""gui.inspector — 選択中オブジェクトのプロパティパネル（PCB Inspector）.

公開API: InspectorPanel
依存:     gui.inspect_model (Qt 非依存ロジック), 外部: PySide6
不変条件: UI は inspect_model.describe_entity が返した InspectField のリストを
          そのまま順に並べる。種別判定や検証は inspect_model 側の責務。
          編集→「適用」で apply_fields を呼び、成果を delete_requested/applied
          シグナルで親に通知する（Board 更新と保存は親 = MainWindow の責務）。

シグナル:
  applied(entity)           適用が成功した（呼び出し側が再描画/保存をする）
  delete_requested(entity)  「削除」ボタン
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QFormLayout, QLabel, QLineEdit, QComboBox,
    QPushButton, QHBoxLayout, QScrollArea, QFrame,
)

from .inspect_model import describe_entity, apply_fields, InspectField

__all__ = ["InspectorPanel"]


class InspectorPanel(QWidget):
    applied = Signal(object)
    delete_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entity = None
        self._board = None
        self._widgets: dict = {}             # name -> QWidget (LineEdit/ComboBox)
        self._readonly = set()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self._title = QLabel("No selection")
        self._title.setStyleSheet("font-weight: bold;")
        outer.addWidget(self._title)

        line = QFrame(); line.setFrameShape(QFrame.HLine); outer.addWidget(line)

        # フィールド群はスクロール内に配置（大きい部品でも切れない）
        self._form_host = QWidget()
        self._form_layout = QFormLayout(self._form_host)
        scroll = QScrollArea(); scroll.setWidget(self._form_host)
        scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll, 1)

        self._status = QLabel("")
        self._status.setStyleSheet("color: #888;")
        outer.addWidget(self._status)

        btns = QHBoxLayout()
        self._apply_btn = QPushButton("Apply")
        self._apply_btn.clicked.connect(self._on_apply)
        self._delete_btn = QPushButton("Delete")
        self._delete_btn.clicked.connect(self._on_delete)
        btns.addWidget(self._apply_btn); btns.addWidget(self._delete_btn)
        outer.addLayout(btns)

        self.set_entity(None, board=None)

    # --- 公開 API ----------------------------------------------------------
    def set_entity(self, entity, *, board=None):
        """選択を切り替え。entity=None で空表示。"""
        self._entity = entity
        self._board = board
        title, fields = describe_entity(entity, board=board)
        self._title.setText(title)
        self._status.setText("")
        self._rebuild_form(fields)
        self._apply_btn.setEnabled(entity is not None and self._has_editable(fields))
        self._delete_btn.setEnabled(entity is not None and self._is_deletable(entity))

    # --- 内部 --------------------------------------------------------------
    @staticmethod
    def _has_editable(fields) -> bool:
        return any(f.kind != "readonly" for f in fields)

    @staticmethod
    def _is_deletable(entity) -> bool:
        # Pad (タプル) は部品の一部なので単独削除しない。
        # Track/Via/Component は削除可能。
        from ..pcb import Track, Via, ComponentInst
        return isinstance(entity, (Track, Via, ComponentInst))

    def _rebuild_form(self, fields):
        # 既存ウィジェットを破棄
        while self._form_layout.rowCount():
            self._form_layout.removeRow(0)
        self._widgets.clear()
        self._readonly.clear()
        for f in fields:
            self._add_row(f)

    # net 系のフィールドだけ free text を許す（新規ネット名を打てるように）。
    # 層・面・回転は誤入力で物理的に存在しない層名等が保存されるのを防ぐため strict。
    _FREE_TEXT_FIELDS = frozenset({"net"})

    def _add_row(self, f: InspectField):
        if f.kind == "readonly":
            w = QLabel(f.value)
            w.setStyleSheet("color: #aaa;")
            self._readonly.add(f.name)
        elif f.kind == "choice":
            cb = QComboBox()
            cb.setEditable(f.name in self._FREE_TEXT_FIELDS)
            for c in f.choices:
                cb.addItem(c)
            # 既存値が候補に無ければ追加（古い盤を開いても表示できるように）
            if cb.findText(f.value) < 0:
                cb.addItem(f.value)
            cb.setCurrentText(f.value)
            w = cb
        else:
            w = QLineEdit(f.value)
        self._widgets[f.name] = w
        self._form_layout.addRow(f.label, w)

    def _collect_values(self) -> dict:
        out = {}
        for name, w in self._widgets.items():
            if name in self._readonly:
                continue
            if isinstance(w, QComboBox):
                out[name] = w.currentText().strip()
            elif isinstance(w, QLineEdit):
                out[name] = w.text().strip()
        return out

    def _on_apply(self):
        if self._entity is None:
            return
        result = apply_fields(self._entity, self._collect_values())
        self._status.setText(result.message)
        if result.ok and result.changed > 0:
            self.applied.emit(self._entity)

    def _on_delete(self):
        if self._entity is None:
            return
        self.delete_requested.emit(self._entity)
