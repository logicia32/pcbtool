"""gui.drc_panel — DRC 違反パネル (下ドック).

公開API: DRCPanel
依存:     pcb.drc.DRCIssue (構造のみ参照、import 不要), 外部: PySide6
不変条件: 下ドックに置き、`set_issues(list[DRCIssue])` で内容を上書き。行ダブルクリック
          または Enter で `issue_selected(DRCIssue)` を発火。上位 (MainWindow) は
          where 座標を scene 座標に変換して centerOn する。
表示形式: "kind  layer  message" を 1 行に整形。where が None の Issue も載せるが、
          選択しても上位がスキップする (where=None → ジャンプ先なし)。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton)

__all__ = ["DRCPanel"]

# QListWidgetItem に DRCIssue を保持するためのデータロール
_ROLE_ISSUE = Qt.UserRole + 1


class DRCPanel(QWidget):
    """DRC 違反一覧パネル.

    Signals:
      issue_selected(object): 選択された DRCIssue (where=None もあり得る)
      rerun_requested(): 「再実行」ボタン押下
    """
    issue_selected = Signal(object)
    rerun_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        # ヘッダ: 件数表示 + 再実行ボタン
        h = QHBoxLayout()
        self._summary = QLabel("DRC not run")
        h.addWidget(self._summary, 1)
        self._btn_rerun = QPushButton("Re-run")
        self._btn_rerun.clicked.connect(self.rerun_requested.emit)
        h.addWidget(self._btn_rerun)
        v.addLayout(h)
        # リスト本体
        # クリック (singleClicked) / 矢印キー → currentItemChanged が拾う。
        # ダブルクリックや Enter は itemActivated が単独で発火する
        # (itemDoubleClicked と二重接続すると signal が重複するので張らない)。
        self._list = QListWidget()
        self._list.itemActivated.connect(self._on_activated)
        self._list.currentItemChanged.connect(self._on_current_changed)
        v.addWidget(self._list, 1)
        self._issues: list = []

    # --- API ---------------------------------------------------------------
    def set_issues(self, issues) -> None:
        """違反リストで内容を上書き. issues は list[DRCIssue]."""
        self._issues = list(issues)
        self._list.clear()
        if not self._issues:
            self._summary.setText("DRC: no violations ✓")
            return
        self._summary.setText(f"DRC: {len(self._issues)} violations")
        for iss in self._issues:
            layer = getattr(iss, "layer", None) or "-"
            kind = getattr(iss, "kind", "?")
            msg = getattr(iss, "message", str(iss))
            item = QListWidgetItem(f"[{kind}]  {layer}  —  {msg}")
            item.setData(_ROLE_ISSUE, iss)
            where = getattr(iss, "where", None)
            if where is None:
                # ジャンプ先なしは見た目を薄くする
                f = item.font(); f.setItalic(True); item.setFont(f)
            self._list.addItem(item)

    def clear(self) -> None:
        self._issues = []
        self._list.clear()
        self._summary.setText("DRC not run")

    def issue_count(self) -> int:
        return len(self._issues)

    def current_issue(self):
        """現在ハイライト中の DRCIssue (なければ None)."""
        it = self._list.currentItem()
        return it.data(_ROLE_ISSUE) if it is not None else None

    def select_index(self, idx: int) -> None:
        """テスト用: 行を選択して issue_selected を発火."""
        if 0 <= idx < self._list.count():
            self._list.setCurrentRow(idx)
            self._on_activated(self._list.item(idx))

    # --- 内部 --------------------------------------------------------------
    def _on_activated(self, item):
        if item is None:
            return
        iss = item.data(_ROLE_ISSUE)
        if iss is not None:
            self.issue_selected.emit(iss)

    def _on_current_changed(self, current, _previous):
        # 矢印キーで選択を移動したときも親に通知する (centerOn 用)
        if current is None:
            return
        iss = current.data(_ROLE_ISSUE)
        if iss is not None:
            self.issue_selected.emit(iss)
