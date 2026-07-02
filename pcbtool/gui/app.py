"""gui.app — メインウィンドウ + 起動エントリ（ヘッドレスPNG出力対応）.

公開API: run, MainWindow, snapshot
依存:     pcb(io/autoroute/drc), gui(scene/view/colors), 外部: PySide6
不変条件: エンジンは in-process 呼び出し。ファイル監視で外部編集(CLI/スクリプトの route/edit)を
          自動リロード→再描画。--snapshot は offscreen で PNG を書き、画面なしでも自己検証可。
          配線は AI 専任。人間は外形・部品配置・keepout・取り付け穴・ルール・DRC のみ触る。

キーバインド:
  O       基板外形編集モード（頂点ドラッグ/挿入/削除、Enter 確定、Esc 取消）
  Q       単位 mil ↔ mm 切替（ステータスバー座標）
  L       レイヤパネル開閉
  End     シーン再構築（強制再描画）
  Home    カーソル位置へパン
  PgUp/Dn カーソル中心ズーム
  Esc     外形編集中なら取消。それ以外はハイライト/DRCマーカー解除。
  Enter   外形編集中なら確定。
  Space   全体表示（Fit）
  F5      再読込
  右クリック  Find Similar Objects ポップアップ（同層/同ネット/同種別/同部品/詳細条件）
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

__all__ = ["run", "MainWindow", "snapshot"]


def _load(path):
    from ..pcb import io
    return io.load(path)


def snapshot(pcb_path, png_path, width=1400, height=1000) -> str:
    """画面なし(offscreen)で基板をPNGに描画。自己検証用。

    QApplication が未生成の時のみ `QT_QPA_PLATFORM=offscreen` を効かせる
    （既に生成済みなら Qt は当該プラットフォームでロード済みで、ここで
    環境変数を変えても手遅れ。誤解を避けるため明示的に分岐する）。
    """
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import Qt, QRectF
    from .scene import build_scene
    if QApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication(["snap"])
    else:
        app = QApplication.instance()
    scene = build_scene(_load(pcb_path))
    src = scene.itemsBoundingRect().adjusted(-2e6, -2e6, 2e6, 2e6)
    img = QImage(width, height, QImage.Format_RGB32)
    img.fill(scene.backgroundBrush().color())
    pn = QPainter(img)
    pn.setRenderHint(QPainter.Antialiasing, True)
    scene.render(pn, QRectF(0, 0, width, height), src, Qt.KeepAspectRatio)
    pn.end()
    img.save(str(png_path))
    return str(png_path)


def run(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pcbtool.gui", description="pcbtool native GUI")
    ap.add_argument("cmd", nargs="?", default="open",
                    choices=["open", "snapshot"])
    ap.add_argument("file", help=".pcb.json")
    ap.add_argument("--out", help="snapshot output PNG", default="board.png")
    a = ap.parse_args(argv)

    if a.cmd == "snapshot":
        print(snapshot(a.file, a.out))
        return 0

    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    win = MainWindow(a.file)
    win.resize(1400, 950)
    win.show()
    win.view.fit()
    return app.exec()


def _make_window():
    from PySide6.QtWidgets import (
        QMainWindow, QDockWidget, QListWidget, QListWidgetItem, QStatusBar,
        QToolBar, QLabel, QComboBox, QPushButton, QToolButton,
        QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QPlainTextEdit,
        QScrollArea)
    from PySide6.QtCore import Qt, QFileSystemWatcher, QTimer
    from PySide6.QtGui import QKeySequence, QShortcut
    from ..core import from_internal
    from .scene import (build_scene, scene_layers, set_layer_visible,
                        add_item,
                        add_drc_markers, clear_drc_markers,
                        set_outline_edit_handles, clear_outline_edit_handles,
                        set_outline_edit_preview,
                        item_entity)
    from .view import BoardView
    from .inspector import InspectorPanel
    from .drc_panel import DRCPanel
    from .editors import (PolygonEditor, OutlineAdapter, NewOutlineAdapter,
                           PolygonAdapter)
    from ..pcb import Polygon, Pad, PadShape

    class _MainWindow(QMainWindow):
        def __init__(self, path):
            super().__init__()
            self.path = str(Path(path))
            # 先送り#2: 軽量操作履歴 (<base>.history.jsonl への append-only ログ)。
            from .op_history import OpHistory
            self._history = OpHistory(self.path)
            self.view = BoardView()
            # Step 4: 2 行ログ + 展開ボタン. central widget を QSplitter にして
            # canvas (view) とログを縦分割. dock 化すると DRC dock と tab 化して
            # 邪魔になるので central で抱え込む.
            self._log_panel = self._build_log_panel()
            self._central_splitter = QSplitter(Qt.Vertical)
            self._central_splitter.addWidget(self.view)
            self._central_splitter.addWidget(self._log_panel)
            self._central_splitter.setStretchFactor(0, 1)
            self._central_splitter.setStretchFactor(1, 0)
            self._central_splitter.setCollapsible(0, False)
            self._central_splitter.setCollapsible(1, False)
            self.setCentralWidget(self._central_splitter)
            self.setStatusBar(QStatusBar())
            self._coord_label = QLabel(" — ")
            self.statusBar().addPermanentWidget(self._coord_label)
            # statusBar.showMessage を一切変更せず messageChanged 経由でログ転記.
            # severity 判定は後回し (全行同色, 後で着色可).
            self.statusBar().messageChanged.connect(self._on_status_message)
            self._suppress_reload = False
            self._unit = "mil"           # Q キーで mil ↔ mm
            self._cursor_nm = (0, 0)
            self._auto_drc = True        # autoroute 後に自動DRC
            # 多角形編集 (Phase 1/2)。_edit_kind が None = 編集モード外。
            # "outline" = Board.outline 編集、"keepout_new" = 新規 keepout 作成。
            # "mech_new" = メカニカル線描画 (closed/open とも、_mech_layer 上).
            self._poly_editor: PolygonEditor | None = None
            self._edit_kind: str | None = None
            self._edit_target = None                 # 編集対象 (Polygon entity 等)
            self._edit_layer = "keepout"             # keepout 作成時の層
            self._mech_layer = "mech1"               # mech 描画の対象層 (mech1/2/3)
            self._edit_grid_nm = 100_000             # 0.1mm スナップ
            self._edit_hit_radius_nm = 400_000       # 頂点ヒット半径 (0.4mm)
            # 取り付け穴 (Phase 3)。クリックで NPTH Pad を配置。
            self._hole_place_mode = False
            self._hole_inner_nm = 3_200_000          # M3 用 3.2mm
            self._hole_outer_nm = 6_000_000          # ランド外径 6mm
            self._hole_corner_margin_nm = 3_500_000  # 四隅から内側 3.5mm
            # 部品配置 (Phase 4)。クリックで ComponentInst を 1 つ配置。
            self._library = self._load_libraries()
            self._comp_template = None               # 配置中のフットプリント名
            self._comp_rotation = 0
            self._comp_side = "top"
            self._comp_designator_prefix = "U"
            # 部品の複数選択 + ドラッグ移動 (Protel99SE 流: Shift+左クリックで選択)
            self._selected_comps: list = []          # ComponentInst の順序付き集合
            self._drag_start_xy = None               # 移動ドラッグ開始時の (x_nm,y_nm)
            self._drag_offset = (0, 0)               # スナップ済みオフセット (nm)
            self._build_menu()
            self._build_mode_bar()                # Step 2: 常時表示モードバー
            self.addToolBarBreak(Qt.TopToolBarArea)  # 既存ツールバーを次行へ
            self._build_toolbar()
            # Step 3: チェックボックス排除 → 色トグルチップに置換.
            # 旧 QListWidget は残さない (Surgical: dead state を増やさない).
            self._layer_chips: dict = {}    # layer_name -> QToolButton
            # Step 7: layer 可視性の永続化. _layer_chips は scene_layers が
            # 一時的に空になると消えるため、ユーザが OFF にした層の状態は
            # ここに保持して再登場時に復元する.
            self._layer_visibility: dict = {}   # layer_name -> bool
            self._layer_panel = self._build_layer_panel()
            self._layer_dock = QDockWidget("Layers", self)
            self._layer_dock.setWidget(self._layer_panel)
            self.addDockWidget(Qt.RightDockWidgetArea, self._layer_dock)
            # PCB Inspector パネル（選択中オブジェクトのプロパティ表示・編集）
            self._inspector = InspectorPanel()
            self._inspector.applied.connect(self._on_inspector_applied)
            self._inspector.delete_requested.connect(self._on_inspector_delete)
            self._inspector_dock = QDockWidget("PCB Inspector", self)
            self._inspector_dock.setWidget(self._inspector)
            self.addDockWidget(Qt.RightDockWidgetArea, self._inspector_dock)
            # DRC 違反パネル (下ドック, Phase 6).
            # Step 4 拡張: 表示は Log に統合したのでドックは初期非表示.
            # DRCPanel 自体は backing model として保持 (set_issues / issue_count
            # を使う既存テスト・既存ロジックの互換性のため).
            self._drc_panel = DRCPanel()
            self._drc_panel.issue_selected.connect(self._on_drc_issue_selected)
            self._drc_panel.rerun_requested.connect(self.do_drc)
            self._drc_dock = QDockWidget("DRC Issues", self)
            self._drc_dock.setWidget(self._drc_panel)
            self.addDockWidget(Qt.BottomDockWidgetArea, self._drc_dock)
            self._drc_dock.setVisible(False)         # Log に統合済み
            # ビューからの通知
            self.view.picked.connect(self._on_pick)
            self.view.cursor_moved.connect(self._on_cursor)
            # 編集モード (Phase 1〜): 外形編集中だけドラッグイベントを受ける
            self.view.edit_press.connect(self._on_edit_press)
            self.view.edit_move.connect(self._on_edit_move)
            self.view.edit_release.connect(self._on_edit_release)
            self.view.delete_pressed.connect(self._on_edit_delete)
            # 選択 + ドラッグ移動: Shift+左クリック → トグル、選択中部品の左ドラッグ → 移動
            self.view.shift_picked.connect(self._on_shift_pick)
            self.view.drag_started.connect(self._on_select_drag_start)
            self.view.drag_moved.connect(self._on_select_drag_move)
            self.view.drag_finished.connect(self._on_select_drag_finish)
            self.view.set_drag_target_check(self._is_selected_comp_item)
            # 編集モード中の左ダブルクリック → 寸法ダイアログ
            self.view.double_clicked.connect(self._on_edit_double_click)
            # Protel流キーバインド
            self._install_shortcuts()
            # 外部編集の自動リロード（CLI/スクリプトの route/edit を観察）
            self._watch = QFileSystemWatcher([self.path], self)
            self._watch.fileChanged.connect(self._on_changed)
            self.reload()

        # ----------------------------- UI 構築 -------------------------------
        # Step 1: メニューバーを 4 つに集約 (File / View / Tools / Help).
        # 旧 "ファイル"/"基板" を分解して機能で再配置。配置系アクションは
        # 暫定で Tools に集約 (Step 2 でモードタブバー化する予定).
        def _build_menu(self):
            # ----- File -----
            fm = self.menuBar().addMenu("File")
            fm.addAction("Board Properties...", self.open_board_props)
            fm.addSeparator()
            self._export_py_act = fm.addAction(
                "Export Python Script...", self.export_python)
            self._export_png_act = fm.addAction(
                "Export PNG...", self.export_png)

            # ----- View -----
            vm = self.menuBar().addMenu("View")
            self._reload_menu_act = vm.addAction("Reload", self.reload)
            vm.addAction("Fit to Window", lambda: self.view.fit())

            # ----- Tools -----
            m = self.menuBar().addMenu("Tools")
            self._oneshot_act = m.addAction("Autoroute", self.do_autoroute)
            self._drc_act = m.addAction("DRC Check", self.do_drc)
            self._auto_drc_act = m.addAction("Auto DRC after Autoroute")
            self._auto_drc_act.setCheckable(True)
            self._auto_drc_act.setChecked(True)
            self._auto_drc_act.toggled.connect(self._toggle_auto_drc)
            m.addSeparator()
            self._outline_edit_act = m.addAction(
                "Edit Outline (O)", self.toggle_outline_edit)
            self._outline_new_act = m.addAction(
                "New Outline (Shift+W)", self.start_outline_new)
            self._keepout_act = m.addAction(
                "Create Keepout (K)", self.toggle_keepout_create)
            self._keepout_layer_act = m.addAction(
                "Cycle Keepout Layer (Shift+K)", self.cycle_keepout_layer)
            self._hole_act = m.addAction(
                "Place Mounting Hole (H)", self.toggle_place_hole)
            self._hole_corners_act = m.addAction(
                "Place Holes at Corners", self.place_holes_at_corners)
            self._comp_act = m.addAction(
                "Place Component (D)", self.toggle_place_component)
            self._mech_act = m.addAction(
                "Draw Mechanical Line (M)", self.start_mech_create)
            self._mech_layer_act = m.addAction(
                "Cycle Mechanical Layer (Shift+M)", self.cycle_mech_layer)

            # ----- Help -----
            hm = self.menuBar().addMenu("Help")
            hm.addAction("Keyboard Shortcuts\tF1", self._show_shortcuts)
            hm.addAction("About", self._show_about)

        def _show_about(self):
            from PySide6.QtWidgets import QMessageBox
            from .. import __version__
            QMessageBox.about(
                self, "About pcbtool",
                f"pcbtool {__version__}\n\n"
                "PCB design tool (Python + PySide6).\n"
                "AI handles autorouting; humans place parts and outline.")

        def _show_shortcuts(self):
            """Help > Keyboard Shortcuts (F1). _SHORTCUTS_DOC からダイアログを構築."""
            from PySide6.QtWidgets import (
                QDialog, QVBoxLayout, QTableWidget, QTableWidgetItem,
                QHeaderView, QDialogButtonBox)
            from PySide6.QtCore import Qt
            dlg = QDialog(self)
            dlg.setWindowTitle("Keyboard Shortcuts")
            dlg.resize(520, 560)
            v = QVBoxLayout(dlg)
            tbl = QTableWidget(len(self._SHORTCUTS_DOC), 3, dlg)
            tbl.setHorizontalHeaderLabels(["Category", "Key", "Action"])
            tbl.verticalHeader().setVisible(False)
            tbl.setEditTriggers(QTableWidget.NoEditTriggers)
            tbl.setSelectionMode(QTableWidget.NoSelection)
            tbl.setFocusPolicy(Qt.NoFocus)
            tbl.setAlternatingRowColors(True)
            prev_cat = None
            for row, (cat, keys, desc) in enumerate(self._SHORTCUTS_DOC):
                cat_item = QTableWidgetItem("" if cat == prev_cat else cat)
                key_item = QTableWidgetItem(keys)
                desc_item = QTableWidgetItem(desc)
                from PySide6.QtGui import QFont
                mono = QFont("DejaVu Sans Mono")
                mono.setStyleHint(QFont.Monospace)
                key_item.setFont(mono)
                tbl.setItem(row, 0, cat_item)
                tbl.setItem(row, 1, key_item)
                tbl.setItem(row, 2, desc_item)
                prev_cat = cat
            tbl.resizeColumnsToContents()
            tbl.horizontalHeader().setSectionResizeMode(
                2, QHeaderView.Stretch)
            v.addWidget(tbl)
            bb = QDialogButtonBox(QDialogButtonBox.Close, parent=dlg)
            bb.rejected.connect(dlg.reject)
            bb.accepted.connect(dlg.accept)
            v.addWidget(bb)
            dlg.exec()

        # ルールプリセット ID → 表示用英語ラベル. PRESETS の日本語ラベルは
        # gui 境界で英語に置換する (pcb/rules.py は今回触らない).
        _PRESET_LABELS_EN = {
            "standard":     "Standard",
            "fine":         "Fine",
            "high_voltage": "High Voltage",
        }

        # Step 6: 単一情報源のショートカット一覧. _install_shortcuts と
        # Help > Keyboard Shortcuts ダイアログの両方がここから生成される.
        # 並び順 = ダイアログ表示順 = _install_shortcuts の登録順.
        _SHORTCUTS_DOC = (
            # (category, keys, description)
            ("View",      "Q",         "Toggle units (mm / mil)"),
            ("View",      "L",         "Toggle layer panel"),
            ("View",      "Space",     "Fit to window"),
            ("View",      "Home",      "Pan to cursor"),
            ("View",      "PgUp",      "Zoom in at cursor"),
            ("View",      "PgDown",    "Zoom out at cursor"),
            ("View",      "End / F5",  "Reload board from disk"),

            ("Mode",      "S",         "Select"),
            ("Mode",      "O",         "Edit / move outline vertices"),
            ("Mode",      "Shift+W",   "Start new outline (Protel Place>Wire)"),
            ("Mode",      "K",         "Create keepout polygon"),
            ("Mode",      "Shift+K",   "Cycle keepout layer (both / top / bottom)"),
            ("Mode",      "M",         "Draw mechanical line"),
            ("Mode",      "Shift+M",   "Cycle mechanical layer"),
            ("Mode",      "H",         "Place mounting hole"),
            ("Mode",      "D",         "Place component"),

            ("Placement", "R",         "Rotate +90° (placement template)"),
            ("Placement", "Shift+R",   "Rotate -90°"),
            ("Placement", "F",         "Flip side (template, or selected components)"),
            ("Placement", "T",         "Side → Top (COMPONENT / KEEPOUT only)"),
            ("Placement", "B",         "Side → Bottom (COMPONENT / KEEPOUT only)"),

            ("Edit",      "Enter",     "Confirm current edit"),
            ("Edit",      "Esc",       "Cancel current edit / clear selection"),

            ("Layers",    "1 – 7",     "Toggle visibility of layer chip 1..7"),

            ("Help",      "F1",        "Show this keyboard shortcuts dialog"),
        )

        # ============================ Log Panel (Step 4) ============================
        # 2 行折りたたみ / 10 行展開のログストリップ. statusBar().showMessage の
        # 呼出を一切変えず messageChanged 経由で append する (Surgical).
        # severity (INFO/WARN/ERROR) 判定は後回し.
        _LOG_COLLAPSED_PX = 44     # 約 2 行
        _LOG_EXPANDED_PX = 168     # 約 10 行

        _LOG_MAX_ROWS = 500          # 上限。超えたら古い行から捨てる
        # 上限超過時の eviction で warn/error を温存するため、各行 item の
        # severity をこのカスタムロールに保持する (Qt.UserRole は issue payload 用)。
        _ROLE_SEVERITY = int(Qt.UserRole) + 1
        _LOG_DRC_COLOR = "#E08040"   # DRC 違反行の色 (橙)
        _LOG_INFO_COLOR = "#aaaaaa"  # 通常メッセージの色 (灰)
        _LOG_WARN_COLOR = "#D9C04A"  # WARN 行の色 (黄)
        _LOG_ERROR_COLOR = "#E05050" # ERROR 行の色 (赤)

        # severity 判定 (先送り#1): 表面の status メッセージ文字列から
        # 重大度を推定する。完全な分類ではなく「見逃すと困る行」を拾うのが目的。
        # 該当ソース: Load failed / Unknown preset / discarded / not found 等。
        _LOG_ERROR_KEYWORDS = (
            "failed", "error", "unknown", "invalid", "cannot", "exception")
        # "no changes" 等の無害な「何も起きなかった」系は info に留め、
        # auto-expand スパムを避ける。
        _LOG_WARN_KEYWORDS = ("discarded", "not found")

        def _log_severity(self, msg: str) -> str:
            """status メッセージ文字列を info/warn/error に分類."""
            low = msg.lower()
            if any(k in low for k in self._LOG_ERROR_KEYWORDS):
                return "error"
            if any(k in low for k in self._LOG_WARN_KEYWORDS):
                return "warn"
            return "info"

        def _build_log_panel(self) -> QWidget:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(2, 0, 2, 0)
            v.setSpacing(0)
            # ヘッダ: "Log" + 展開ボタン (▲/▼) + クリアボタン
            header = QHBoxLayout()
            header.setContentsMargins(4, 0, 4, 0)
            header_label = QLabel("Log")
            header_label.setStyleSheet("color: #888; font-size: 9pt;")
            header.addWidget(header_label)
            header.addStretch(1)
            self._log_expand_btn = QPushButton("▲")
            self._log_expand_btn.setMaximumWidth(28)
            self._log_expand_btn.setFlat(True)
            self._log_expand_btn.setToolTip("Expand (▲) / Collapse (▼)")
            self._log_expand_btn.clicked.connect(self._toggle_log_expand)
            header.addWidget(self._log_expand_btn)
            v.addLayout(header)
            # 本体: QListWidget で各行を独立 item に. DRC 違反行は
            # data(Qt.UserRole) に DRCIssue を持たせ、クリックで canvas ジャンプ.
            self._log_list = QListWidget()
            self._log_list.setStyleSheet(
                "QListWidget { background: #101010; color: #aaaaaa; "
                "font-family: 'DejaVu Sans Mono', monospace; font-size: 9pt; "
                "border: 1px solid #2a2a2a; padding: 0; }"
                "QListWidget::item { padding: 1px 4px; }"
                "QListWidget::item:hover { background: #1c1c1c; }"
                "QListWidget::item:selected { background: #2a2a3a; "
                "color: #ffffff; }")
            self._log_list.itemClicked.connect(self._on_log_item_clicked)
            self._log_expanded = False
            # ノイズ低減: 直前と同一の (info/warn) メッセージは新規行を増やさず
            # 末尾行に (×N) を付けて畳む (syslog 流)。dedup 対象は issue 無しの行。
            self._log_last_msg = None
            self._log_last_severity = None
            self._log_last_count = 1
            self._log_last_item = None
            self._log_list.setFixedHeight(self._LOG_COLLAPSED_PX)
            v.addWidget(self._log_list)
            return w

        def _set_log_expanded(self, expanded: bool):
            """展開状態を bool で一元管理 (height() は offscreen で不定なため)."""
            self._log_expanded = expanded
            self._log_list.setFixedHeight(
                self._LOG_EXPANDED_PX if expanded else self._LOG_COLLAPSED_PX)
            self._log_expand_btn.setText("▼" if expanded else "▲")

        def _toggle_log_expand(self):
            self._set_log_expanded(not self._log_expanded)

        def _log_append(self, msg: str, *, issue=None) -> None:
            """ログに 1 行追加. issue を渡せばその行は DRC 違反として
            橙色 + payload 付き (クリックで canvas ジャンプ可能).

            issue が無い行は文字列から severity を推定し、warn/error は
            着色 + Log パネルを自動展開する (先送り#1: エラー見逃し防止).
            """
            from PySide6.QtCore import QTime
            from PySide6.QtGui import QColor, QBrush
            ts = QTime.currentTime().toString("HH:mm:ss")
            # DRC 違反は確立済みの橙 ⚠ 表現を維持し、auto-expand 上は error 扱い。
            severity = "error" if issue is not None else self._log_severity(msg)
            prefix = "⚠" if severity in ("warn", "error") else " "

            def _ensure_expanded():
                if severity in ("warn", "error") and not self._log_expanded:
                    self._set_log_expanded(True)

            # --- 連続重複の畳み込み (ノイズ低減) ---
            # 直前と同一文言・同一 severity・issue 無し なら末尾行に (×N) を付与。
            # DRC 違反 (issue) 行は各々が固有 payload を持つので畳まない。
            if (issue is None and self._log_last_item is not None
                    and msg == self._log_last_msg
                    and severity == self._log_last_severity):
                try:
                    self._log_last_count += 1
                    self._log_last_item.setText(
                        f"[{ts}] {prefix} {msg} (×{self._log_last_count})")
                    self._log_list.scrollToBottom()
                    _ensure_expanded()
                    return
                except RuntimeError:
                    # 末尾 item が外部 (例: ログ全消去) で破棄され C++ 側が
                    # 死んでいる。dedup 状態をリセットし新規行として続行。
                    self._log_last_item = None

            item = QListWidgetItem(f"[{ts}] {prefix} {msg}")
            color = {
                "error": self._LOG_DRC_COLOR if issue is not None
                else self._LOG_ERROR_COLOR,
                "warn": self._LOG_WARN_COLOR,
                "info": None,
            }[severity]
            if issue is not None:
                item.setData(Qt.UserRole, issue)
            item.setData(self._ROLE_SEVERITY, severity)
            if color is not None:
                item.setForeground(QBrush(QColor(color)))
            self._log_list.addItem(item)
            _ensure_expanded()
            # dedup 状態を更新。issue 行は固有なので次行の畳み込み対象にしない。
            if issue is None:
                self._log_last_msg = msg
                self._log_last_severity = severity
                self._log_last_count = 1
                self._log_last_item = item
            else:
                self._log_last_item = None
            # 上限を超えたら捨てる。ただし warn/error を温存し、最古の info 行を
            # 優先的に捨てる (大量の routine info でエラーが押し出されるのを防ぐ)。
            while self._log_list.count() > self._LOG_MAX_ROWS:
                removed = self._log_list.takeItem(self._evict_index())
                # 末尾 dedup 対象を消した場合は参照を切る (通常起きないが安全策)
                if removed is self._log_last_item:
                    self._log_last_item = None
            # 切り詰め後にスクロール → 一瞬の余分なジャンプを避ける
            self._log_list.scrollToBottom()

        def _evict_index(self) -> int:
            """上限超過時に捨てる行の index を返す。

            最古 (上) から走査し、最新行を除いて最初の info 行を選ぶ。info が
            無ければ最古行 (index 0) を捨てる (ハード上限は必ず守る)。最新行は
            たった今追加した行なので対象から外す。"""
            last = self._log_list.count() - 1     # 最新行は温存対象外にしない
            for i in range(last):                 # [0, last) のみ走査
                it = self._log_list.item(i)
                if it.data(self._ROLE_SEVERITY) not in ("warn", "error"):
                    return i
            return 0                              # 全て warn/error → 最古を捨てる

        def _on_log_item_clicked(self, item) -> None:
            """ログ行クリック: DRCIssue payload があれば canvas ジャンプ."""
            issue = item.data(Qt.UserRole)
            if issue is not None:
                self._on_drc_issue_selected(issue)

        def _on_status_message(self, msg: str):
            """statusBar の messageChanged を捕まえてログに転記."""
            if not msg:
                return                  # 空 = clearMessage 時。ログ汚さない。
            self._log_append(msg)

        # ========================== Mode Tab Bar (Step 2) =========================
        # 画面上部に常時表示するモード選択タブ。SELECT / OUTLINE / MECH / COMPONENT /
        # KEEPOUT / HOLE の 6 つをカラーチップで表示し、現在モードをハイライト。
        # クリック=モード遷移、キーボード (O/M/D/K/H) も既存のショートカット経由で
        # 動作し、150ms ポーリングで sync する (既存 mode handler を一切触らない
        # ため Surgical)。色: 描画系=赤、配置系=青、keepout=黄、neutral=灰。
        # 注: 決定リストは 5 モードだったが、コード上 HOLE が独立モードとして
        # 既存なので 6 タブとし、文言と仕様を一致させた (Surgical preserves reality)。
        def _build_mode_bar(self):
            bar = QToolBar("modes")
            bar.setObjectName("mode_bar")
            bar.setMovable(False)
            self.addToolBar(Qt.TopToolBarArea, bar)

            self._mode_buttons: dict = {}
            # (label, type, handler, shortcut hint)
            modes = [
                ("SELECT",    "neutral", self.on_escape,              "S"),
                ("OUTLINE",   "drawing", self.toggle_outline_edit,    "O"),
                ("MECH",      "drawing", self.start_mech_create,      "M"),
                ("COMPONENT", "placing", self.toggle_place_component, "D"),
                ("KEEPOUT",   "keepout", self.toggle_keepout_create,  "K"),
                ("HOLE",      "placing", self.toggle_place_hole,      "H"),
            ]
            for label, type_, handler, key in modes:
                btn = QPushButton(f" {label} ({key}) ")
                btn.setCheckable(True)
                btn.setAutoExclusive(False)  # 排他は _sync_mode_tabs で管理
                btn.setProperty("modeType", type_)
                btn.setProperty("active", False)
                # 連続切替対応: 別モード中にクリックされたら先に on_escape で
                # 現モードを抜けてから新モードへ遷移する (既存 handler を触らずに
                # 「OUTLINE → MECH → COMPONENT」をポチポチ切替可能にする)。
                btn.clicked.connect(
                    lambda _checked=False, l=label, h=handler:
                        self._on_mode_click(l, h))
                bar.addWidget(btn)
                self._mode_buttons[label] = btn

            # Step 5: Side サブトグル (COMPONENT/KEEPOUT 時のみ表示)
            self._side_label = QLabel("  Side:")
            bar.addWidget(self._side_label)
            self._side_buttons: dict = {}
            for side, key in [("top", "T"), ("bottom", "B")]:
                btn = QPushButton(f" {key} ")
                btn.setCheckable(True)
                btn.setAutoExclusive(False)
                btn.setProperty("modeType", "side")
                btn.setProperty("active", False)
                btn.setMinimumWidth(40)
                btn.clicked.connect(
                    lambda _checked=False, s=side: self._on_side_click(s))
                bar.addWidget(btn)
                self._side_buttons[side] = btn
            self._side_label.setVisible(False)
            for _b in self._side_buttons.values():
                _b.setVisible(False)

            bar.setStyleSheet("""
                QPushButton {
                    padding: 6px 12px; min-width: 110px;
                    border: 1px solid #303030; background: #1a1a1a;
                    color: #888; font-weight: normal; font-size: 11pt;
                }
                QPushButton:hover { background: #2a2a2a; color: #ccc; }
                QPushButton[active="true"][modeType="neutral"] {
                    background: #707070; color: white; font-weight: bold;
                    border: 2px solid #909090; }
                QPushButton[active="true"][modeType="drawing"] {
                    background: #C03030; color: white; font-weight: bold;
                    border: 2px solid #FF5050; }
                QPushButton[active="true"][modeType="placing"] {
                    background: #3050C0; color: white; font-weight: bold;
                    border: 2px solid #5070FF; }
                QPushButton[active="true"][modeType="keepout"] {
                    background: #C0A030; color: #000; font-weight: bold;
                    border: 2px solid #FFE060; }
                QPushButton[modeType="side"] {
                    min-width: 40px; padding: 6px 8px; }
                QPushButton[active="true"][modeType="side"] {
                    background: #3050C0; color: white; font-weight: bold;
                    border: 2px solid #5070FF; }
            """)
            # キー押下や commit/cancel で外部からモード状態が変わるため、
            # ポーリングで sync する。6 ボタンの property polish なので
            # CPU コストは無視できる小ささ。
            self._mode_sync_timer = QTimer(self)
            self._mode_sync_timer.timeout.connect(self._sync_mode_tabs)
            self._mode_sync_timer.start(150)
            self._sync_mode_tabs()

        def _current_mode(self) -> str:
            if self._poly_editor is not None:
                if self._edit_kind in ("outline", "outline_new"):
                    return "OUTLINE"
                if self._edit_kind == "keepout_new":
                    return "KEEPOUT"
                if self._edit_kind == "mech_new":
                    return "MECH"
            if self._hole_place_mode:
                return "HOLE"
            if self._comp_template is not None:
                return "COMPONENT"
            return "SELECT"

        def _on_mode_click(self, target_label: str, handler) -> None:
            """モードタブのクリックを処理。連続モード切替を可能にする.

            - 同モード再クリック  : handler に委譲 (= toggle off, commit など)
            - 他モード → 別モード : on_escape で先に現モードを抜けてから新 handler
            - SELECT クリック    : on_escape のみ (handler==on_escape なので重複呼び不要)

            既存の各 handler (toggle_outline_edit 等) を一切変更せずに済む点が肝。
            """
            cur = self._current_mode()
            if cur == target_label:
                # 同モード再クリック: 既存 handler が toggle off / commit を行う
                handler()
                return
            if cur != "SELECT":
                # 別モード中: まず現モードを抜ける (Esc 相当)
                self.on_escape()
            if target_label != "SELECT":
                # 目標が SELECT なら on_escape で完了済み。それ以外なら新モードへ
                handler()
            # 150ms ポーリング待ちのラグを消すため即時 sync
            self._sync_mode_tabs()

        def _sync_mode_tabs(self):
            if not hasattr(self, "_mode_buttons"):
                return
            cur = self._current_mode()
            for name, btn in self._mode_buttons.items():
                is_active = (name == cur)
                if btn.property("active") != is_active:
                    btn.setProperty("active", is_active)
                    btn.setChecked(is_active)
                    # property-based stylesheet には re-polish が必要
                    btn.style().unpolish(btn)
                    btn.style().polish(btn)
            # Step 5: Side サブトグルの可視性 + active 反映
            if hasattr(self, "_side_buttons"):
                show_side = cur in ("COMPONENT", "KEEPOUT")
                self._side_label.setVisible(show_side)
                for b in self._side_buttons.values():
                    b.setVisible(show_side)
                if show_side:
                    if cur == "COMPONENT":
                        active_side = self._comp_side
                    elif self._edit_layer == "top_keepout":
                        active_side = "top"
                    elif self._edit_layer == "bottom_keepout":
                        active_side = "bottom"
                    else:
                        active_side = None   # KEEPOUT "all" (両面/独立) は両方 off
                    for side, btn in self._side_buttons.items():
                        is_active = (side == active_side)
                        if btn.property("active") != is_active:
                            btn.setProperty("active", is_active)
                            btn.setChecked(is_active)
                            btn.style().unpolish(btn)
                            btn.style().polish(btn)

        def _on_side_click(self, side: str) -> None:
            """Step 5: Side サブトグル / T・B キーの共通ハンドラ.

            COMPONENT: _comp_side を切替 (次クリックから反映).
            KEEPOUT  : _edit_layer を top_keepout / bottom_keepout に切替。
                        編集中の Polygon があれば層を即座に追従。
            それ以外 : no-op (サブトグル非表示なので通常は呼ばれない)。
            """
            cur = self._current_mode()
            if cur == "COMPONENT":
                self._comp_side = side
                self.statusBar().showMessage(
                    f"Place Component: side {side} (applied on next click)")
            elif cur == "KEEPOUT":
                new_layer = "top_keepout" if side == "top" else "bottom_keepout"
                self._edit_layer = new_layer
                if (self._poly_editor is not None and
                        self._edit_kind == "keepout_new" and
                        self._edit_target is not None):
                    self._edit_target.layer = self._edit_layer
                    self._keepout_act.setText(
                        f"Create Keepout (K) — ON [{self._edit_layer}]")
                self.statusBar().showMessage(
                    f"Keepout layer: {self._edit_layer}")
            else:
                return
            self._sync_mode_tabs()

        def _build_toolbar(self):
            from ..pcb.rules import PRESETS
            tb = QToolBar("main"); self.addToolBar(tb)
            tb.addAction("Autoroute", self.do_autoroute)
            tb.addAction("DRC", self.do_drc)
            tb.addSeparator()
            tb.addAction("Fit", lambda: self.view.fit())
            tb.addSeparator()
            tb.addAction("Outline (O)", self.toggle_outline_edit)
            tb.addAction("Keepout (K)", self.toggle_keepout_create)
            tb.addAction("Hole (H)", self.toggle_place_hole)
            tb.addAction("Component (D)", self.toggle_place_component)
            tb.addAction("Mech (M)", self.start_mech_create)
            tb.addSeparator()
            tb.addWidget(QLabel(" Rule: "))
            self._preset_combo = QComboBox()
            # 先頭は「-」(無選択)。プリセットを選んだら apply される。
            self._preset_combo.addItem("—", userData=None)
            for pid, (_label_ja, _fn) in PRESETS.items():
                self._preset_combo.addItem(
                    self._PRESET_LABELS_EN.get(pid, pid), userData=pid)
            self._preset_combo.currentIndexChanged.connect(
                self._on_preset_selected)
            tb.addWidget(self._preset_combo)
            tb.addSeparator()
            # Protel99SE 流: スナップグリッド (配置に影響) と表示グリッド (見え方のみ)
            # を別の Combo に分離。
            from ..core import to_internal as _ti
            tb.addWidget(QLabel(" Snap: "))
            self._grid_combo = QComboBox()
            self._grid_combo.addItem("—", userData=None)
            self._grid_choices = [
                ("0.1 mm",  _ti(0.1, "mm")),
                ("0.25 mm", _ti(0.25, "mm")),
                ("0.5 mm",  _ti(0.5, "mm")),
                ("1 mm",    _ti(1, "mm")),
                ("25 mil",  _ti(25, "mil")),
                ("50 mil",  _ti(50, "mil")),
                ("100 mil", _ti(100, "mil")),
            ]
            for label, nm in self._grid_choices:
                self._grid_combo.addItem(label, userData=int(nm))
            self._grid_combo.currentIndexChanged.connect(
                self._on_grid_selected)
            tb.addWidget(self._grid_combo)

            tb.addWidget(QLabel(" Grid: "))
            # 値は (fine_nm, coarse_nm) のタプル。0 = OFF。
            self._vis_grid_combo = QComboBox()
            self._vis_grid_choices = [
                ("None",                  (0, 0)),
                ("Coarse only (100mil)",  (0, _ti(100, "mil"))),
                ("Fine+Coarse (10/100mil)",
                                          (_ti(10, "mil"), _ti(100, "mil"))),
                ("Fine+Coarse (1/10mm)",
                                          (_ti(1, "mm"), _ti(10, "mm"))),
                ("Fine only (10mil)",     (_ti(10, "mil"), 0)),
            ]
            for label, _v in self._vis_grid_choices:
                self._vis_grid_combo.addItem(label, userData=_v)
            self._vis_grid_combo.currentIndexChanged.connect(
                self._on_vis_grid_selected)
            tb.addWidget(self._vis_grid_combo)

        def _install_shortcuts(self):
            """キーバインド (WindowShortcut コンテキスト).

            ユーザ向け一覧は ``_SHORTCUTS_DOC`` および
            Help > Keyboard Shortcuts (F1) を参照. 新規キーを追加するときは
            ``_SHORTCUTS_DOC`` も同時に更新すること.
            """
            def s(seq, cb):
                sc = QShortcut(QKeySequence(seq), self)
                sc.activated.connect(cb)
                return sc

            # --- View ---------------------------------------------------------
            s("Q", self.toggle_unit)
            s("L", self.toggle_layer_panel)
            s("Space", lambda: self.view.fit())
            s("Home", self.view.pan_to_cursor)
            s("PgUp", lambda: self.view.zoom_at_cursor(1.25))
            s("PgDown", lambda: self.view.zoom_at_cursor(1 / 1.25))
            s("End", self.reload)                       # Protel 風 reload
            s("F5", self.reload)                        # 汎用 reload

            # --- Mode (タブクリックと同じ _on_mode_click を経由し,
            # KEEPOUT 中に M 等の連続切替で _reject_if_outline_editing に
            # 拒否されないようにする. S は SELECT = Esc 相当.) ----------------
            s("S", lambda: self._on_mode_click("SELECT", self.on_escape))
            s("O", lambda: self._on_mode_click("OUTLINE", self.toggle_outline_edit))
            s("Shift+W", self.start_outline_new)        # Protel Place>Wire 流儀
            s("K", lambda: self._on_mode_click("KEEPOUT", self.toggle_keepout_create))
            s("Shift+K", self.cycle_keepout_layer)
            s("M", lambda: self._on_mode_click("MECH", self.start_mech_create))
            s("Shift+M", self.cycle_mech_layer)
            s("H", lambda: self._on_mode_click("HOLE", self.toggle_place_hole))
            s("D", lambda: self._on_mode_click("COMPONENT", self.toggle_place_component))

            # --- Placement modifiers (T/B は COMPONENT/KEEPOUT 時のみ意味を持つ;
            # _on_side_click 内で _current_mode をチェックして no-op 判定する.) -
            s("R", lambda: self.rotate_place_template(90))
            s("Shift+R", lambda: self.rotate_place_template(-90))
            s("F", self.flip_place_template)
            s("T", lambda: self._on_side_click("top"))
            s("B", lambda: self._on_side_click("bottom"))

            # --- Edit confirm / cancel ---------------------------------------
            s("Return", self._on_enter)
            s("Enter", self._on_enter)
            s("Esc", self.on_escape)

            # --- Layer chips (1〜7 で上から i 番目を toggle. QLineEdit 等の
            # 入力欄が focus を持つ間は Qt がキーイベントを先に消費するので,
            # テキスト入力中に誤発火しない -- Q キーと同じ流儀.) --------------
            for _i in range(7):
                s(str(_i + 1),
                  lambda idx=_i: self._toggle_layer_by_index(idx))

            # --- Help --------------------------------------------------------
            s("F1", self._show_shortcuts)

        # ----------------------------- データ更新 ----------------------------
        def reload(self):
            from ..pcb import io
            edit_canceled = False
            if self._poly_editor is not None:
                self._poly_editor.cancel()
                self._poly_editor = None
                prev_kind = self._edit_kind
                self._edit_kind = None
                self._edit_target = None
                self.view.set_edit_mode(False)
                self._outline_edit_act.setText("Edit Outline (O)")
                self._keepout_act.setText("Create Keepout (K)")
                # mech_new 中 reload で _mech_act の
                # "— ON [...]" が残るリセット漏れ. outline/keepout と同じく戻す.
                self._mech_act.setText("Draw Mechanical Line (M)")
                edit_canceled = prev_kind or "edit"
            # 配置モード (穴・部品) は board 差し替え後の next-click 暴発を防ぐ
            # ため reload 時に必ず解除する
            if self._hole_place_mode:
                self._hole_place_mode = False
                self._hole_act.setText("Place Mounting Hole (H)")
            if self._comp_template is not None:
                self._comp_template = None
                self._comp_rotation = 0
                self._comp_side = "top"
                self._comp_act.setText("Place Component (D)")
            # 選択中の ComponentInst は古い board の参照なので捨てる。
            # ドラッグ移動 (自分の save→reload) では _suppress_reload で
            # こちらの分岐は通らないので、ユーザ視点では選択は維持される。
            self._selected_comps = []
            self._drag_start_xy = None
            self._drag_offset = (0, 0)
            try:
                self.board = io.load(self.path)
            except Exception as e:
                self.statusBar().showMessage(f"Load failed: {e}")
                return
            scene = build_scene(self.board)
            # 旧 scene を明示破棄 + View の drag 中間状態をリセット
            old = self.view.scene()
            self.view.cancel_drag()
            self.view.setScene(scene)
            if old is not None and old is not scene:
                old.deleteLater()
            # board が変わったので DRC 違反一覧は古くなる → クリア
            if hasattr(self, "_drc_panel"):
                self._drc_panel.clear()
            self._refresh_layers(scene)
            self._sync_grid_combo()
            self._sync_vis_grid_combo()
            # 表示グリッドは Snap とは別 (Protel99SE 流)
            self.view.set_visible_grid(
                getattr(self.board, "visible_grid_fine", 0),
                getattr(self.board, "visible_grid_coarse", 0),
                getattr(self.board, "grid_style", "lines"))
            self.setWindowTitle(f"pcbtool — {Path(self.path).name}  [{self.board.name}]")
            msg = (f"{len(self.board.objects)} objects / "
                   f"{len(self.board.nets())} nets")
            if edit_canceled:
                msg += f"  ({edit_canceled} edit cancelled by reload)"
            self.statusBar().showMessage(msg)

        # ============================ Layer Chips (Step 3) ============================
        # 層名 → (短縮ラベル, hex 色, 既定表示). PCB CAD 慣習色:
        #   top=赤 / bottom=青 / silk=白系 / mask=灰系 / paste=ピンク / edge=黄 /
        #   keepout=紫 / mech=橙系 / ratsnest=シアン.
        # 未知層は灰でフォールバック (LAYER_CHIP_DEFAULT).
        _LAYER_CHIP_INFO = {
            "top":             ("TOP",   "#C03030", True),
            "bottom":          ("BOT",   "#3050C0", True),
            "top_silk":        ("SLK-T", "#E0E0E0", True),
            "bottom_silk":     ("SLK-B", "#909090", True),
            "top_mask":        ("MSK-T", "#7A7AAA", False),
            "bottom_mask":     ("MSK-B", "#5A5A8A", False),
            "top_paste":       ("PST-T", "#C0A0C0", False),
            "bottom_paste":    ("PST-B", "#A080A0", False),
            "edge_cuts":       ("EDG",   "#FFD030", True),
            "outline":         ("OUT",   "#FFD030", True),
            "keepout":         ("KO",    "#9040A0", True),
            "top_keepout":     ("KO-T",  "#C060C0", True),
            "bottom_keepout":  ("KO-B",  "#7040A0", True),
            "mech1":           ("M1",    "#FF8030", True),
            "mech2":           ("M2",    "#E07040", True),
            "mech3":           ("M3",    "#C06050", True),
            "ratsnest":        ("RAT",   "#30C0C0", True),
            "multi":           ("MUL",   "#C0C040", True),
        }

        def _chip_info_for(self, name: str) -> tuple:
            """未知層は名前先頭 5 文字 + 灰でフォールバック (一律既定表示)."""
            if name in self._LAYER_CHIP_INFO:
                return self._LAYER_CHIP_INFO[name]
            return (name.upper()[:5], "#808080", True)

        @staticmethod
        def _chip_text_color_for(hex_color: str) -> str:
            """背景の輝度から文字色を決める (黒 or 白). 視認性を確保."""
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            return "#000" if luminance > 140 else "#fff"

        def _apply_chip_style(self, btn):
            """visible なら塗り (背景=層色), 非表示なら枠のみ (背景=暗)."""
            color = btn.property("layer_color") or "#808080"
            visible = bool(btn.property("lyr_on"))
            if visible:
                text = self._chip_text_color_for(color)
                btn.setStyleSheet(
                    f"QToolButton {{ background: {color}; color: {text}; "
                    f"border: 2px solid {color}; padding: 4px 10px; "
                    f"font-weight: bold; font-size: 10pt; }}")
            else:
                btn.setStyleSheet(
                    f"QToolButton {{ background: #1a1a1a; color: {color}; "
                    f"border: 2px solid {color}; padding: 4px 10px; "
                    f"font-weight: normal; font-size: 10pt; }}")

        def _build_layer_panel(self) -> QWidget:
            """Layers ドック中身を作る (空コンテナ; チップは _refresh_layers で生成).

            先送り#3: カスタム mech 層などでチップが増え、ドック高を超えても
            全層をトグルできるよう QScrollArea で包む。チップの生成/破棄は従来通り
            `_layer_chip_layout` (inner の縦レイアウト) に対して行う。"""
            inner = QWidget()
            self._layer_chip_layout = QVBoxLayout(inner)
            self._layer_chip_layout.setContentsMargins(6, 6, 6, 6)
            self._layer_chip_layout.setSpacing(3)
            self._layer_chip_layout.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)        # 幅はドックに追従、縦のみスクロール
            scroll.setWidget(inner)
            # 横は基本不要 (widgetResizable で幅追従) だが、ドックを極端に
            # 狭めた時に長い層名が切れないよう AsNeeded で逃がす。
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self._layer_scroll = scroll
            return scroll

        def _refresh_layers(self, scene):
            """色トグルチップを scene のレイヤに合わせて再生成.

            既存チップの visible 状態は層名キーで引き継ぐ (Inspector 適用や
            ドラッグ確定などで scene が作り直されても、利用者が消した層は
            復活させない)。

            Step 7: 一旦 scene から消えた層が後で再登場するケースに備え、
            `_layer_visibility` (永続辞書) を優先参照する。`_layer_chips`
            の prev は同セッション内のフォールバックとして残す。"""
            prev = {n: bool(b.property("lyr_on"))
                    for n, b in self._layer_chips.items()}
            # 古いチップを破棄 (Layout の stretch は末尾に残るので addStretch は維持)
            for b in self._layer_chips.values():
                self._layer_chip_layout.removeWidget(b)
                b.setParent(None)
                b.deleteLater()
            self._layer_chips.clear()
            # 新規チップ生成。scene_layers() は sorted() なので
            # bottom が top より前に来てしまう。PCB CAD 慣習で「top → bottom →
            # silk → mask → paste → edge → keepout → mech」の順に並べ替える。
            _priority = ["top", "bottom",
                         "top_silk", "bottom_silk",
                         "top_mask", "bottom_mask",
                         "top_paste", "bottom_paste",
                         "edge_cuts", "outline",
                         "keepout", "top_keepout", "bottom_keepout",
                         "mech1", "mech2", "mech3",
                         "multi", "ratsnest"]
            def _layer_sort_key(n):
                try:
                    return (0, _priority.index(n))
                except ValueError:
                    return (1, n)
            for name in sorted(scene_layers(scene), key=_layer_sort_key):
                label, color, default_vis = self._chip_info_for(name)
                # 優先順: 永続辞書 → 同セッションの prev → デフォルト
                if name in self._layer_visibility:
                    visible = self._layer_visibility[name]
                else:
                    visible = prev.get(name, default_vis)
                btn = QToolButton()
                btn.setText(label)
                btn.setCheckable(True)
                btn.setChecked(visible)
                btn.setMinimumWidth(72)
                btn.setProperty("layer_color", color)
                # 注意: "visible" は QWidget の built-in property と衝突するので
                # カスタム名 "lyr_on" を使う (衝突すると setProperty が widget の
                # show/hide を切り替え、値が読めなくなる).
                btn.setProperty("lyr_on", visible)
                btn.setToolTip(f"{name}  (toggle visibility)")
                self._apply_chip_style(btn)
                btn.toggled.connect(
                    lambda v, n=name, b=btn: self._on_layer_chip_toggled(n, v, b))
                # 末尾 stretch の手前に挿入
                idx = self._layer_chip_layout.count() - 1
                self._layer_chip_layout.insertWidget(idx, btn)
                self._layer_chips[name] = btn
                if not visible:
                    set_layer_visible(scene, name, False)

        def _on_layer_chip_toggled(self, name: str, visible: bool, btn) -> None:
            btn.setProperty("lyr_on", visible)
            self._apply_chip_style(btn)
            # Step 7: ユーザ操作を永続辞書にも記録 (scene 再構築で消える層の状態保持)
            self._layer_visibility[name] = visible
            if self.view.scene() is not None:
                set_layer_visible(self.view.scene(), name, visible)

        def _toggle_layer_by_index(self, i: int) -> None:
            """1〜7 キーで上から i 番目のチップを toggle.

            QShortcut は WindowShortcut なので、子 widget にフォーカス
            があっても window 内で発火する。Inspector の QLineEdit や footprint
            filter で数字を入力中に layer 切替へ飛ばないよう、編集系 widget が
            focus を持つ間は無視する (input は通過させる)。
            """
            from PySide6.QtWidgets import (
                QApplication, QLineEdit, QTextEdit, QPlainTextEdit,
                QAbstractSpinBox, QComboBox)
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit,
                               QAbstractSpinBox, QComboBox)):
                return
            items = list(self._layer_chips.values())
            if 0 <= i < len(items):
                items[i].toggle()

        def _on_changed(self, _p):
            # エディタの保存で監視が外れることがあるため貼り直し + 少し遅延して再読込
            if self.path not in self._watch.files():
                self._watch.addPath(self.path)
            if self._suppress_reload:                # 自分の保存は無視（ライブ描画を維持）
                self._suppress_reload = False
                return
            QTimer.singleShot(120, self.reload)

        # ----------------------------- ルート系 ------------------------------
        def do_autoroute(self):
            if self._reject_if_outline_editing("autoroute"):
                return
            from ..pcb import autoroute, io
            res = autoroute(self.board)
            io.save(self.board, self.path)           # 監視→自動再描画
            self._history.record("autoroute", routed=res.routed,
                                 remaining=res.remaining)
            self.statusBar().showMessage(
                f"Autoroute: routed {res.routed} / remaining {res.remaining}")
            if self._auto_drc:
                QTimer.singleShot(200, self.do_drc)

        # ----------------------------- DRC -----------------------------------
        def do_drc(self):
            # 編集中は未確定形状が board に反映されておらず、結果が誤解を招く
            if self._reject_if_outline_editing("DRC"):
                return
            from ..pcb import run_drc
            scene = self.view.scene()
            issues = run_drc(self.board)
            if scene is not None:
                n = add_drc_markers(scene, issues)
            else:
                n = 0
            # DRC panel は backing model として保持 (テスト互換). 表示は Log に統合.
            self._drc_panel.set_issues(issues)
            head = f"DRC: {len(issues)} violations (markers {n})"
            tail = f" — {issues[0]}" if issues else " (none)"
            self.statusBar().showMessage(head + tail)
            # 違反 1 件 = Log 1 行 (橙 + ⚠ + payload). クリックで canvas ジャンプ.
            for iss in issues:
                layer = getattr(iss, "layer", None) or "-"
                kind = getattr(iss, "kind", "?")
                msg = getattr(iss, "message", str(iss))
                self._log_append(f"[{kind}] {layer} — {msg}", issue=iss)
            # 違反行は error severity なので _log_append が自動展開する
            # (先送り#1 で auto-expand を severity 経由に一元化)。

        def _on_drc_issue_selected(self, issue):
            """DRC パネルの行クリック: その場所へ centerOn."""
            where = getattr(issue, "where", None)
            if where is None:
                return
            x, y = where
            # 板座標 (Y+ up) → シーン座標 (Y+ down) は Y 反転
            from PySide6.QtCore import QPointF
            self.view.centerOn(QPointF(float(x), float(-y)))

        def _toggle_auto_drc(self, on: bool):
            self._auto_drc = on
            self.statusBar().showMessage(
                f"Auto DRC: {'ON (run after autoroute)' if on else 'OFF'}")

        # ----------------------------- エクスポート (Phase 7) ---------------
        def export_python(self, dest: str | None = None) -> str | None:
            """Board を Python スクリプトに書き出す (one-way / best-effort)."""
            if self._reject_if_busy("export"):
                return None
            if dest is None:
                from PySide6.QtWidgets import QFileDialog
                default = str(Path(self.path).with_suffix("").with_suffix(".py"))
                dest, _ = QFileDialog.getSaveFileName(
                    self, "Export Python Script", default,
                    "Python (*.py)")
                if not dest:
                    return None
            from ..pcb import py_export
            saved = py_export.save_python(self.board, dest)
            self.statusBar().showMessage(f"Python export: {saved}")
            return saved

        def export_png(self, dest: str | None = None) -> str | None:
            """Board を PNG に書き出す (render.render を呼ぶ)."""
            if self._reject_if_busy("export"):
                return None
            if dest is None:
                from PySide6.QtWidgets import QFileDialog
                default = str(Path(self.path).with_suffix("").with_suffix(".png"))
                dest, _ = QFileDialog.getSaveFileName(
                    self, "Export PNG", default, "PNG (*.png)")
                if not dest:
                    return None
            from ..render import render
            saved = render(self.board, dest)
            self.statusBar().showMessage(f"PNG export: {saved}")
            return saved

        # ----------------------------- ルールプリセット ---------------------
        def apply_preset(self, preset_id: str) -> None:
            """Board.rules にプリセットを適用 → 保存 → 自動再描画.

            scope=='all' のルールのみ置換し、ネット個別等の個別ルールは維持
            (rules.apply_preset の挙動)。編集/配置モード中は受け付けない."""
            if self._reject_if_busy("apply rule preset"):
                return
            from ..pcb import io
            from ..pcb.rules import apply_preset, PRESETS
            if preset_id not in PRESETS:
                self.statusBar().showMessage(
                    f"Unknown preset: {preset_id}"); return
            self.board.rules = apply_preset(self.board.rules, preset_id)
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record("apply_preset", preset=preset_id)
            # PRESETS の label は日本語なので gui 境界で英語に置換.
            label = self._PRESET_LABELS_EN.get(preset_id, preset_id)
            self.statusBar().showMessage(f"Applied rule preset: {label}")

        def _on_preset_selected(self, idx: int) -> None:
            """ComboBox 選択時: 先頭 (—) なら何もしない。それ以外なら適用."""
            pid = self._preset_combo.itemData(idx)
            if not pid:
                return
            self.apply_preset(pid)
            # 適用後は先頭の「—」に戻す (再選択で再適用可能にする)
            self._preset_combo.blockSignals(True)
            self._preset_combo.setCurrentIndex(0)
            self._preset_combo.blockSignals(False)

        # ----------------------------- グリッド ---------------------------
        def _on_grid_selected(self, idx: int) -> None:
            nm = self._grid_combo.itemData(idx)
            if nm is None:
                return
            self.set_grid(int(nm))

        def set_grid(self, grid_nm: int) -> None:
            """Snap グリッド (board.grid) を更新して保存。
            表示グリッドは独立 (Protel99SE 流)。"""
            from ..pcb import io
            self.board.grid = int(grid_nm)
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record("set_grid", grid_nm=int(grid_nm))
            self.statusBar().showMessage(f"Snap grid: {grid_nm} nm")
            self._sync_grid_combo()
            # 編集中なら editor のスナップも追従させる
            if self._poly_editor is not None:
                try:
                    self._poly_editor.grid_nm = int(grid_nm)
                except Exception:
                    pass

        def _on_vis_grid_selected(self, idx: int) -> None:
            v = self._vis_grid_combo.itemData(idx)
            if v is None:
                return
            fine_nm, coarse_nm = v
            self.set_visible_grid(int(fine_nm), int(coarse_nm))

        def set_visible_grid(self, fine_nm: int, coarse_nm: int,
                              style: str = "") -> None:
            from ..pcb import io
            self.board.visible_grid_fine = int(fine_nm or 0)
            self.board.visible_grid_coarse = int(coarse_nm or 0)
            if style in ("lines", "dots"):
                self.board.grid_style = style
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "set_visible_grid",
                fine_nm=self.board.visible_grid_fine,
                coarse_nm=self.board.visible_grid_coarse,
                style=self.board.grid_style)
            self.view.set_visible_grid(
                self.board.visible_grid_fine,
                self.board.visible_grid_coarse,
                self.board.grid_style)
            self._sync_vis_grid_combo()

        def open_board_props(self):
            """基板プロパティダイアログ: 外形線幅 / 表示グリッド を編集."""
            from PySide6.QtWidgets import QDialog
            from .board_props import BoardPropsDialog
            dlg = BoardPropsDialog(self.board, parent=self, unit=self._unit)
            if dlg.exec() != QDialog.Accepted:
                return
            v = dlg.values()
            self.board.outline_width = int(v["outline_width"])
            self.board.visible_grid_fine = int(v["visible_grid_fine"])
            self.board.visible_grid_coarse = int(v["visible_grid_coarse"])
            self.board.grid_style = v["grid_style"]
            # 外形線幅変更を scene に反映 (build_scene で OUTLINE pen が変わる)。
            # _rebuild_scene_after_edit が io.save も担うので明示 save はしない:
            # 二重 save は QFileSystemWatcher に 2 イベントを生み、1 回分しか
            # 抑止しない _suppress_reload を擦り抜けて余計な reload を誘発する
            #。record は保存成功後に行う。
            self._rebuild_scene_after_edit()
            self._history.record(
                "board_props", outline_width=self.board.outline_width,
                visible_grid_fine=self.board.visible_grid_fine,
                visible_grid_coarse=self.board.visible_grid_coarse,
                grid_style=self.board.grid_style)
            # 表示グリッドも view に反映
            self.view.set_visible_grid(
                self.board.visible_grid_fine,
                self.board.visible_grid_coarse,
                self.board.grid_style)
            self._sync_vis_grid_combo()
            self.statusBar().showMessage("Board properties updated")

        def _sync_vis_grid_combo(self) -> None:
            if not hasattr(self, "_vis_grid_combo"):
                return
            cur = (int(getattr(self.board, "visible_grid_fine", 0) or 0),
                   int(getattr(self.board, "visible_grid_coarse", 0) or 0))
            self._vis_grid_combo.blockSignals(True)
            matched = False
            for i in range(self._vis_grid_combo.count()):
                if self._vis_grid_combo.itemData(i) == cur:
                    self._vis_grid_combo.setCurrentIndex(i); matched = True
                    break
            if not matched:
                # 一致なしならインデックス -1 (空表示)
                self._vis_grid_combo.setCurrentIndex(-1)
            self._vis_grid_combo.blockSignals(False)

        def _sync_grid_combo(self) -> None:
            """現在の board.grid を ComboBox に反映 (シグナル抑止)。
            プリセット外の値なら先頭の "—" を選ぶ (どれかを誤表示しない)。"""
            if not hasattr(self, "_grid_combo"):
                return
            g = getattr(self.board, "grid", 0)
            self._grid_combo.blockSignals(True)
            matched = False
            for i in range(self._grid_combo.count()):
                if self._grid_combo.itemData(i) == g:
                    self._grid_combo.setCurrentIndex(i)
                    matched = True
                    break
            if not matched:
                # "—" (idx=0) に落とす。userData=None なので _on_grid_selected は no-op
                self._grid_combo.setCurrentIndex(0)
            self._grid_combo.blockSignals(False)

        # ----------------------------- ピック ------------------------------
        def _on_pick(self, it, xy):
            scene = self.view.scene()
            if scene is None:
                return
            # 部品配置モード中はクリック = ComponentInst 追加
            if self._comp_template is not None:
                self._place_component_at(xy)
                return
            # 取り付け穴配置モード中はクリック = 穴追加
            if self._hole_place_mode:
                self._place_hole_at(xy)
                return
            # それ以外は Inspector へ素性を渡す
            entity = item_entity(it)
            self._inspector.set_entity(entity, board=self.board)
            self.statusBar().showMessage(
                f"Selected: {type(entity).__name__ if entity else 'none'}")

        def clear_selection_visuals(self):
            scene = self.view.scene()
            if scene is None:
                return
            clear_drc_markers(scene)
            self.statusBar().showMessage("DRC markers cleared")

        # ----------------------------- 部品 選択 + 移動 -----------------------
        # Protel99SE 流: Shift+左クリックで部品をトグル選択 (構成アイテムを黄色化)、
        # 選択中部品上の左ドラッグでまとめて移動。
        # 当たり判定は「全パッドのワールド座標 bbox」内に座標が入るか。
        # これで pad の隙間でもシルクでも、部品の長方形内ならどこでも選択できる。
        def _comp_of(self, it):
            """シーンアイテム → 親 ComponentInst (該当なら) を返す.

            pad 行は entity=(comp,pad)。silk アイテムは _K_COMPONENT データに
            親部品が貼られている (scene.py 側で自動)。"""
            e = item_entity(it)
            if e is not None:
                if isinstance(e, tuple) and len(e) == 2:
                    obj = e[0]
                    if getattr(obj, "KIND", None) == "component":
                        return obj
                if getattr(e, "KIND", None) == "component":
                    return e
            # silk 等は _K_COMPONENT 経由
            if it is not None:
                owner = it.data(6)   # _K_COMPONENT
                if getattr(owner, "KIND", None) == "component":
                    return owner
            return None

        def _comp_bbox(self, comp):
            """部品の bbox = 全 pad のワールド位置 (size 込み) の min/max.

            返り値: (xmin, ymin, xmax, ymax) (板座標, nm)。
            pad が無ければ at 中心 1mm 角を返す."""
            pads = getattr(comp, "pads", None)
            if not pads:
                cx, cy = comp.at
                return (cx - 1_000_000, cy - 1_000_000,
                        cx + 1_000_000, cy + 1_000_000)
            xs, ys = [], []
            for pad in pads:
                wx, wy = comp.pad_world(pad)
                sw, sh = pad.size
                # 回転後の包含半径として大きい方の半分を取る (粗い近似で十分)
                r = max(sw, sh) / 2
                xs.extend([wx - r, wx + r])
                ys.extend([wy - r, wy + r])
            return (int(min(xs)), int(min(ys)),
                    int(max(xs)), int(max(ys)))

        def _comp_at_point(self, xy):
            """xy (板座標) を含む ComponentInst を返す。重なり時は最小 bbox を優先
            (= 視覚的に密な=内側の部品)。範囲外なら None.

            ※ 大きい部品 (DIP-28 等) の bbox が小さい部品 (R0805) を覆っていても、
              小さい方が選ばれる。これがないと、近接配置時に誤った部品が掴まれる."""
            x, y = xy
            hits = []
            for c in self.board.of_kind("component"):
                x0, y0, x1, y1 = self._comp_bbox(c)
                if x0 <= x <= x1 and y0 <= y <= y1:
                    area = (x1 - x0) * (y1 - y0)
                    hits.append((area, c))
            if not hits:
                return None
            hits.sort(key=lambda t: t[0])
            return hits[0][1]

        def _is_selected_comp_item(self, it, xy=None) -> bool:
            """View からのコールバック: 押下点 or 押下アイテムが選択中部品なら True.

            優先順: ヒットアイテムの親部品 (パッド/シルク直接ヒット) → bbox 最小一致.
            これで「パッドの上を確実に掴める」+「隙間でも bbox 内なら掴める」両立."""
            if not self._selected_comps:
                return False
            if self._poly_editor is not None:
                return False                              # 編集中は移動禁止
            if self._hole_place_mode or self._comp_template is not None:
                return False                              # 配置モード中も禁止
            comp = self._comp_of(it)
            if comp is None and xy is not None:
                comp = self._comp_at_point(xy)
            return comp is not None and comp in self._selected_comps

        def _refresh_selection_visuals(self):
            from .scene import set_selection_outlines
            scene = self.view.scene()
            if scene is None:
                return
            set_selection_outlines(scene, self._selected_comps,
                                   offset_nm=self._drag_offset)

        def _on_shift_pick(self, it, xy):
            # 優先順: 直接ヒットしたパッド/シルクの親部品 (明確) → bbox 最小一致.
            # この順なら、bbox が重なっている場合でも「クリックした実物」の
            # 部品が選ばれて、ユーザの直感と一致する.
            comp = self._comp_of(it) or self._comp_at_point(xy)
            if comp is None:
                self.statusBar().showMessage(
                    "Shift+click: outside component bounding box")
                return
            if comp in self._selected_comps:
                self._selected_comps.remove(comp)
                msg = f"Deselected: {comp.designator} (total {len(self._selected_comps)})"
            else:
                self._selected_comps.append(comp)
                msg = f"Selected: {comp.designator} (total {len(self._selected_comps)})"
            self._refresh_selection_visuals()
            self.statusBar().showMessage(msg)

        def clear_selection(self):
            if not self._selected_comps:
                return
            self._selected_comps.clear()
            self._drag_offset = (0, 0)
            self._refresh_selection_visuals()
            self.statusBar().showMessage("Selection cleared")

        def _snap_to_grid(self, dx: int, dy: int) -> tuple:
            g = getattr(self.board, "grid", 0) or 1
            return (int(round(dx / g)) * g, int(round(dy / g)) * g)

        def _on_select_drag_start(self, xy):
            self._drag_start_xy = (int(xy[0]), int(xy[1]))
            self._drag_offset = (0, 0)
            self.statusBar().showMessage(
                f"Move started: {len(self._selected_comps)} component(s)")

        def _on_select_drag_move(self, xy):
            if self._drag_start_xy is None:
                return
            dx = int(xy[0]) - self._drag_start_xy[0]
            dy = int(xy[1]) - self._drag_start_xy[1]
            self._drag_offset = self._snap_to_grid(dx, dy)
            self._refresh_selection_visuals()

        def _on_select_drag_finish(self, xy):
            if self._drag_start_xy is None:
                return
            dx, dy = self._drag_offset
            self._drag_start_xy = None
            self._drag_offset = (0, 0)
            if dx == 0 and dy == 0:
                self._refresh_selection_visuals()
                self.statusBar().showMessage("No movement")
                return
            for c in self._selected_comps:
                c.at = (c.at[0] + dx, c.at[1] + dy)
            from ..pcb import io
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "move", dx=dx, dy=dy,
                designators=[getattr(c, "designator", None)
                             for c in self._selected_comps])
            # シーンを作り直して位置を反映、黄色枠を引き直す
            from .scene import build_scene as _bs
            scene = _bs(self.board)
            self.view.setScene(scene)
            self._refresh_layers(scene)
            self._refresh_selection_visuals()
            self.statusBar().showMessage(
                f"Move complete: dx={dx} dy={dy} ({len(self._selected_comps)} component(s))")

        # ------------------------- Inspector 適用 -------------------------
        def _on_inspector_applied(self, entity):
            """Inspector から「適用」されたとき: 保存→再描画→Inspector 再表示。

            entity は in-place 更新済み。レイヤ・幅などジオメトリ系を変えた可能性が
            あるので、scene を全再構築する（小規模盤なら無視できるコスト）。
            適用後に Inspector の表示も更新する（部品番号変更後の見出し等を最新化）。"""
            from ..pcb import io
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "edit", entity=type(entity).__name__,
                designator=getattr(entity, "designator", None),
                layer=getattr(entity, "layer", None))
            # 内部再描画（reload() より軽い: ファイルは触らず scene のみ作り直し）
            from .scene import build_scene as _bs
            scene = _bs(self.board)
            self.view.setScene(scene)
            self._refresh_layers(scene)
            self._inspector.set_entity(entity, board=self.board)
            self.statusBar().showMessage("Inspector: applied and saved")

        def _on_inspector_delete(self, entity):
            from ..pcb import io
            # Pad はタプルだが Inspector 側で削除ボタンを disabled にしているため
            # ここには来ない。Track/Via/ComponentInst の単体エンティティのみ対象。
            # identity (`is`) で削除する。dataclass の == だと同値の別個体が消える危険。
            n_before = len(self.board.objects)
            self.board.objects[:] = [o for o in self.board.objects if o is not entity]
            if len(self.board.objects) == n_before:
                self.statusBar().showMessage("Delete: target not found")
                return
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "delete", entity=type(entity).__name__,
                designator=getattr(entity, "designator", None))
            from .scene import build_scene as _bs
            scene = _bs(self.board)
            self.view.setScene(scene)
            self._refresh_layers(scene)
            self._inspector.set_entity(None, board=self.board)
            self.statusBar().showMessage(
                f"Delete: removed {type(entity).__name__} from Board")

        # ============================ 多角形編集 (Phase 1/2) ============================
        # kind="outline"      : Board.outline を編集 (OutlineAdapter)
        # kind="keepout_new"  : 新規 keepout Polygon を作成 (空クリックで頂点追加)
        # kind="polygon_edit" : 既存 Polygon entity の頂点編集 (PolygonAdapter)
        # 動作:
        #   - 既存頂点クリック → ドラッグで移動
        #   - 辺中点 "+" クリック → そこに新頂点を挿入してドラッグ
        #   - 空クリック → keepout_new のときのみ末尾に頂点追加
        #   - Delete → 直近の頂点を削除
        #   - Enter / モードキー → 確定 (adapter.set + save)
        #   - Esc → キャンセル

        def _reject_if_outline_editing(self, what: str) -> bool:
            """外形/keepout/多角形いずれかの編集中なら拒否してメッセージ表示。
            選択ハイライトは passive 状態なので、新モード突入時に自動で解除."""
            if self._selected_comps:
                self.clear_selection()
            if self._poly_editor is not None:
                self.statusBar().showMessage(
                    f"Cannot {what} while editing. Press Enter to commit or Esc to cancel first.")
                return True
            return False

        def _reject_if_busy(self, what: str) -> bool:
            """多角形編集 OR 配置モード (穴/部品) のいずれか進行中なら拒否。

            配置モード (`_hole_place_mode` / `_comp_template`) 同士の同時 ON、
            および編集中の DRC / プリセット適用などのモード衝突を防ぐ。
            部品選択ハイライトは「passive 状態」なので拒否ではなく自動クリア."""
            # 選択は別モードに入るときに自動で解除 (黄色塗りが残らないように)
            if self._selected_comps:
                self.clear_selection()
            if self._reject_if_outline_editing(what):
                return True
            if self._hole_place_mode:
                self.statusBar().showMessage(
                    f"Cannot {what} while in Hole placement. Press Esc to exit first.")
                return True
            if self._comp_template is not None:
                self.statusBar().showMessage(
                    f"Cannot {what} while in Component placement. Press Esc to exit first.")
                return True
            return False

        # ============================ 取り付け穴 (Phase 3) ============================
        # NPTH (Non-Plated Through Hole): Pad(hole>0, layer="multi", net="", plated=False) で表現。
        # H キーで配置モード入退室。クリックする度に 1 穴ずつ追加し、ファイルへ保存。
        # 「四隅配置」ヘルパーは Board.outline の bbox から角を内側にオフセットして 4 穴一括配置。

        def _make_mounting_hole(self, x: int, y: int) -> Pad:
            return Pad(name="", at=(int(x), int(y)),
                       size=(self._hole_outer_nm, self._hole_outer_nm),
                       shape=PadShape.ROUND, hole=self._hole_inner_nm,
                       layer="multi", net="", plated=False)

        def toggle_place_hole(self):
            # ON にしようとしている時のみ他モードを排他チェック (OFF は常に許可)
            if not self._hole_place_mode and self._reject_if_busy("place hole"):
                return
            self._hole_place_mode = not self._hole_place_mode
            if self._hole_place_mode:
                self._hole_act.setText("Place Mounting Hole (H) — ON")
                inner_mm = self._hole_inner_nm / 1_000_000
                outer_mm = self._hole_outer_nm / 1_000_000
                self.statusBar().showMessage(
                    f"Mounting Hole: click to place / H to exit  "
                    f"[hole φ{inner_mm:.2f}mm / land φ{outer_mm:.2f}mm]")
            else:
                self._hole_act.setText("Place Mounting Hole (H)")
                self.statusBar().showMessage("Mounting Hole: placement mode off")

        def _place_hole_at(self, xy):
            """配置モード中のクリック点に NPTH 穴を 1 つ追加。"""
            from ..pcb import io
            hole = self._make_mounting_hole(xy[0], xy[1])
            self.board.add(hole)
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record("place_hole", at=[int(xy[0]), int(xy[1])],
                                  hole_nm=self._hole_inner_nm)
            scene = self.view.scene()
            if scene is not None:
                add_item(scene, hole, self.board)
            inner_mm = self._hole_inner_nm / 1_000_000
            self.statusBar().showMessage(
                f"Mounting Hole: added @ ({xy[0]},{xy[1]})  φ{inner_mm:.2f}mm")

        # ============================ 部品配置 (Phase 4) ============================
        # メニュー「部品を配置」→ フットプリント選択 → 配置モード ON。
        # クリックの度に Footprint.instantiate(designator, at, rotation, side) で
        # ComponentInst を Board に追加。R/Shift+R で 90° 回転、F で上下面切替。
        # designator は U1, U2, ... のように既存と衝突しないよう自動採番。

        def _load_libraries(self):
            from ..library import store as libstore
            lib = libstore.builtin()
            # フットプリント数を増やすために examples 配下を見つけて自動マージする。
            # 失敗しても無視 (ユーザーが必要なら手動 merge 可能)。
            from pathlib import Path as _P
            extra = (_P(__file__).resolve().parents[2]
                     / "examples" / "footprints.lib.json")
            if extra.exists():
                try:
                    lib.merge(libstore.load(str(extra)))
                except Exception:
                    pass
            return lib

        def _next_designator(self) -> str:
            from ..pcb import ComponentInst
            used = {o.designator for o in self.board.objects
                    if isinstance(o, ComponentInst)}
            i = 1
            while f"{self._comp_designator_prefix}{i}" in used:
                i += 1
            return f"{self._comp_designator_prefix}{i}"

        def choose_footprint_to_place(self):
            """フットプリント一覧ダイアログを開いて、選択結果で配置モードに入る。"""
            if self._reject_if_busy("place component"):
                return
            if not self._library.footprints:
                self.statusBar().showMessage(
                    "Place Component: library has no footprints")
                return
            from PySide6.QtWidgets import (
                QDialog, QVBoxLayout, QListWidget, QDialogButtonBox, QLineEdit)
            dlg = QDialog(self)
            dlg.setWindowTitle("Select Footprint")
            layout = QVBoxLayout(dlg)
            search = QLineEdit(); search.setPlaceholderText("Filter...")
            lst = QListWidget()
            for name in sorted(self._library.footprints):
                lst.addItem(name)
            layout.addWidget(search); layout.addWidget(lst)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
            layout.addWidget(bb)

            def _filter(text):
                t = text.lower()
                for i in range(lst.count()):
                    it = lst.item(i)
                    it.setHidden(t not in it.text().lower())
            search.textChanged.connect(_filter)
            if lst.count() > 0:
                lst.setCurrentRow(0)
            if dlg.exec() != dlg.DialogCode.Accepted:
                return
            it = lst.currentItem()
            if it is None:
                return
            self.start_place_component(it.text())

        def start_place_component(self, footprint_name: str):
            """指定フットプリント名で配置モードに入る (テストでも使う公開 API)。"""
            if self._reject_if_busy("place component"):
                return
            if footprint_name not in self._library.footprints:
                self.statusBar().showMessage(
                    f"Place Component: footprint not registered {footprint_name!r}")
                return
            self._comp_template = footprint_name
            self._comp_rotation = 0
            self._comp_side = "top"
            self._comp_act.setText(f"Place Component (D) — ON [{footprint_name}]")
            self.statusBar().showMessage(
                f"Place Component [{footprint_name}]: click=place / R=rotate / "
                f"F=flip side / D/Esc=exit")

        def end_place_component(self):
            self._comp_template = None
            self._comp_act.setText("Place Component (D)")
            self.statusBar().showMessage("Component placement: mode off")

        def toggle_place_component(self):
            if self._comp_template is not None:
                self.end_place_component()
                return
            self.choose_footprint_to_place()

        def _place_component_at(self, xy):
            from ..pcb import io
            if self._comp_template is None:
                return
            fp = self._library.footprints[self._comp_template]
            designator = self._next_designator()
            comp = fp.instantiate(
                designator=designator,
                at=(int(xy[0]), int(xy[1])),
                rotation=self._comp_rotation,
                side=self._comp_side)
            self.board.add(comp)
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "place_component", designator=designator,
                footprint=self._comp_template, at=[int(xy[0]), int(xy[1])],
                rotation=self._comp_rotation, side=self._comp_side)
            scene = self.view.scene()
            if scene is not None:
                add_item(scene, comp, self.board)
            self.statusBar().showMessage(
                f"Place Component: {designator} [{self._comp_template}] "
                f"@ ({xy[0]},{xy[1]}) rot={self._comp_rotation}° side={self._comp_side}")

        def rotate_place_template(self, delta: int):
            """配置中のテンプレートの回転を delta だけ変える。delta は +/-90。"""
            if self._comp_template is None:
                return
            self._comp_rotation = (self._comp_rotation + delta) % 360
            self.statusBar().showMessage(
                f"Place Component: rotation {self._comp_rotation}° (applied on next click)")

        def flip_place_template(self):
            if self._comp_template is None:
                # Step 5: 配置中でなければ選択部品をフリップ (なければ no-op)
                self._flip_selected_components()
                return
            self._comp_side = "bottom" if self._comp_side == "top" else "top"
            self.statusBar().showMessage(
                f"Place Component: side {self._comp_side} (applied on next click)")
            self._sync_mode_tabs()

        def _flip_selected_components(self):
            """選択中の ComponentInst を top↔bottom 反転.

            drag_finish と同じパターンで in-place 更新→save→scene 再構築→
            selection_visuals 再描画。これにより `_selected_comps` の参照
            (Python オブジェクト) が生き続け、選択が保持される。
            """
            if not self._selected_comps:
                self.statusBar().showMessage("Flip: no selection")
                return
            from ..pcb import io
            from .scene import build_scene as _bs
            for c in self._selected_comps:
                c.side = "bottom" if c.side == "top" else "top"
            self._suppress_reload = True
            io.save(self.board, self.path)
            self._history.record(
                "flip", designators=[getattr(c, "designator", None)
                                     for c in self._selected_comps])
            scene = _bs(self.board)
            self.view.setScene(scene)
            self._refresh_layers(scene)
            self._refresh_selection_visuals()
            self.statusBar().showMessage(
                f"Flip: {len(self._selected_comps)} component(s)")

        def place_holes_at_corners(self):
            """Board.outline の bbox から内側に margin だけオフセットして 4 隅に配置。"""
            if self._reject_if_outline_editing("place at corners"):
                return
            if not self.board.outline or len(self.board.outline) < 3:
                self.statusBar().showMessage(
                    "Place at Corners: no board outline")
                return
            xs = [p[0] for p in self.board.outline]
            ys = [p[1] for p in self.board.outline]
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = min(ys), max(ys)
            margin = self._hole_corner_margin_nm
            # margin が大きすぎて bbox に収まらない場合は配置しない
            if x_max - x_min < 2 * margin or y_max - y_min < 2 * margin:
                self.statusBar().showMessage(
                    "Place at Corners: board too small for margin")
                return
            corners = [(x_min + margin, y_min + margin),
                       (x_max - margin, y_min + margin),
                       (x_max - margin, y_max - margin),
                       (x_min + margin, y_max - margin)]
            for x, y in corners:
                self.board.add(self._make_mounting_hole(x, y))
            # _rebuild_scene_after_edit が io.save も担う (二重 save 回避;
            # open_board_props と同じ _suppress_reload レース対策)。record は保存後。
            self._rebuild_scene_after_edit()
            self._history.record("place_hole", count=4, where="corners",
                                  hole_nm=self._hole_inner_nm)
            self.statusBar().showMessage(
                f"Mounting Hole: 4 placed at corners (inset {margin/1_000_000:.1f}mm)")

        def _begin_poly_edit(self, kind: str, adapter, *,
                              target=None, status_msg: str = ""):
            """共通: editor を作って view を編集モードへ。

            スナップ単位は board.grid を優先 (背景の薄いグリッド線と一致)。
            board.grid が 0/未設定の場合のみフォールバック値 (0.1mm)。"""
            snap = int(getattr(self.board, "grid", 0)) or self._edit_grid_nm
            self._poly_editor = PolygonEditor(adapter, grid_nm=snap)
            self._poly_editor.begin()
            self._edit_kind = kind
            self._edit_target = target
            self._edit_selected_vertex = -1
            self._edit_drag_active = False
            self.view.set_edit_mode(True)
            self._refresh_edit_handles()
            if status_msg:
                self.statusBar().showMessage(status_msg)

        def _end_poly_edit(self) -> bool:
            """commit() を呼んで editor を畳む。書き込みがあったかを返す。"""
            wrote = self._poly_editor.commit() if self._poly_editor else False
            self._poly_editor = None
            self._edit_kind = None
            self._edit_target = None
            self.view.set_edit_mode(False)
            scene = self.view.scene()
            if scene is not None:
                clear_outline_edit_handles(scene)
            return wrote

        def _rebuild_scene_after_edit(self):
            """編集確定後はシーンを作り直す (Polygon/outline 形状が変わったため)。

            以下の 2 点を反映:
              - 旧 QGraphicsScene を deleteLater で明示破棄 (Qt メモリリーク回避)
              - View の drag 中間状態をリセット (古い press_pos / drag_pending を切る)
            """
            from ..pcb import io
            # io.save が例外で抜けると _suppress_reload=True が残り、
            # 次のファイル変更通知を _on_changed が黙って無視してしまう (再描画
            # されなくなる)。失敗時はフラグを戻して例外を上に伝える。
            self._suppress_reload = True
            try:
                io.save(self.board, self.path)
            except Exception:
                self._suppress_reload = False
                raise
            from .scene import build_scene as _bs
            scene = _bs(self.board)
            old = self.view.scene()
            self.view.cancel_drag()
            self.view.setScene(scene)
            if old is not None and old is not scene:
                old.deleteLater()
            self._refresh_layers(scene)

        # --- 外形編集 (O キー) ---
        def toggle_outline_edit(self):
            # 編集モード中の再押下 → 確定
            if self._poly_editor is not None and self._edit_kind == "outline":
                self.commit_outline_edit()
                return
            if self._poly_editor is not None and self._edit_kind == "outline_new":
                self.commit_outline_new()
                return
            if self._reject_if_outline_editing("edit outline"):
                return
            # 外形が無ければ「新規作成モード」へ自動遷移 (Protel99SE Place>Track 風).
            if not self.board.outline:
                self.start_outline_new()
                return
            self._outline_edit_act.setText("Edit Outline (O) — ON")
            self._begin_poly_edit(
                "outline", OutlineAdapter(self.board),
                status_msg=("Edit Outline: drag vertex=move / midpoint+=insert / "
                            "Delete=remove / Enter=commit / Esc=cancel"))

        def start_outline_new(self):
            """外形を一から作成 (Shift+O または空 board での O キー).

            既存 board.outline は触らず、commit 時に NewOutlineAdapter が
            書き戻す。Esc キャンセルなら既存外形を温存."""
            if self._reject_if_outline_editing("create outline"):
                return
            self._outline_edit_act.setText("Edit Outline (O) — Creating new")
            self._begin_poly_edit(
                "outline_new", NewOutlineAdapter(self.board),
                status_msg=("New Outline: click to add vertex / "
                            "dotted line follows cursor / "
                            "double-click (or Enter) to commit / Esc to cancel"))

        def commit_outline_edit(self):
            if self._poly_editor is None:
                return
            wrote = self._end_poly_edit()
            self._outline_edit_act.setText("Edit Outline (O)")
            if wrote:
                self._rebuild_scene_after_edit()
                self._history.record("outline_edit",
                                     vertices=len(self.board.outline))
                self.statusBar().showMessage("Edit Outline: committed and saved")
            else:
                self.statusBar().showMessage("Edit Outline: no changes")

        def commit_outline_new(self):
            """外形新規作成の確定。2 頂点 = 開いた線、3+ = 閉じた多角形.
            2 頂点未満なら editor 側で破棄される (MIN_VERTICES=2)."""
            if self._poly_editor is None:
                return
            wrote = self._end_poly_edit()
            self._outline_edit_act.setText("Edit Outline (O)")
            if wrote:
                self._rebuild_scene_after_edit()
                n = len(self.board.outline)
                shape = "open polyline" if n == 2 else "closed polygon"
                self._history.record("outline_new", vertices=n, shape=shape)
                self.statusBar().showMessage(f"New Outline: {n} vertices / {shape}")
            else:
                self.statusBar().showMessage("New Outline: discarded (fewer than 2 vertices)")

        def cancel_outline_edit(self):
            if self._poly_editor is None:
                return
            self._poly_editor.cancel()
            self._poly_editor = None
            self._edit_kind = None
            self.view.set_edit_mode(False)
            self._outline_edit_act.setText("Edit Outline (O)")
            scene = self.view.scene()
            if scene is not None:
                clear_outline_edit_handles(scene)
            self.statusBar().showMessage("Edit Outline: cancelled")

        def cancel_outline_new(self):
            """新規作成の Esc キャンセル。adapter が set() を呼ばないので既存
            board.outline は保持される."""
            self.cancel_outline_edit()
            self.statusBar().showMessage("New Outline: cancelled (existing outline preserved)")

        # --- Keep-out 新規作成 (K キー) ---
        # 空クリックで頂点追加 → 3 頂点以上で Enter 確定 → Polygon(layer=…) 追加。
        # adapter は「新規 Polygon の outline」を一時的に持つだけの薄いラッパ。
        def toggle_keepout_create(self):
            if self._poly_editor is not None and self._edit_kind == "keepout_new":
                self.commit_keepout_create()
                return
            if self._reject_if_outline_editing("create keepout"):
                return
            # 新規 Polygon: 空 outline で開始。commit 時に Board.add する。
            new_poly = Polygon(outline=[], layer=self._edit_layer, net="")
            self._keepout_act.setText(f"Create Keepout (K) — ON [{self._edit_layer}]")
            self._begin_poly_edit(
                "keepout_new", PolygonAdapter(new_poly), target=new_poly,
                status_msg=(f"Create Keepout [{self._edit_layer}]: click to add vertex / "
                            "drag vertex=move / Delete=remove / Enter=commit / Esc=cancel"))

        def commit_keepout_create(self):
            if self._poly_editor is None or self._edit_kind != "keepout_new":
                return
            poly = self._edit_target
            wrote = self._end_poly_edit()
            self._keepout_act.setText("Create Keepout (K)")
            if wrote and poly is not None and len(poly.outline) >= 2:
                # 自動で閉じない。閉じたい時はユーザが最後に開始点をもう一度
                # クリックする (= 末尾頂点 == 先頭頂点) のが Protel 流儀.
                poly.closed = False
                self.board.add(poly)
                self._rebuild_scene_after_edit()
                self._history.record("keepout_create",
                                     vertices=len(poly.outline), layer=poly.layer)
                self.statusBar().showMessage(
                    f"Create Keepout: {len(poly.outline)} vertices / "
                    f"line / layer {poly.layer}")
            else:
                self.statusBar().showMessage("Create Keepout: discarded (fewer than 2 vertices)")

        def cancel_keepout_create(self):
            if self._poly_editor is None:
                return
            self._poly_editor.cancel()
            self._poly_editor = None
            self._edit_kind = None
            self._edit_target = None
            self.view.set_edit_mode(False)
            self._keepout_act.setText("Create Keepout (K)")
            scene = self.view.scene()
            if scene is not None:
                clear_outline_edit_handles(scene)
            self.statusBar().showMessage("Create Keepout: cancelled")

        def cycle_keepout_layer(self):
            """Keep-out 作成中の対象層を順送り (keepout / top_keepout / bottom_keepout)。"""
            order = ["keepout", "top_keepout", "bottom_keepout"]
            try:
                i = order.index(self._edit_layer)
            except ValueError:
                i = 0
            self._edit_layer = order[(i + 1) % len(order)]
            # 編集中の Polygon の層も即座に追従
            if (self._poly_editor is not None and
                    self._edit_kind == "keepout_new" and self._edit_target is not None):
                self._edit_target.layer = self._edit_layer
                self._keepout_act.setText(
                    f"Create Keepout (K) — ON [{self._edit_layer}]")
            self.statusBar().showMessage(
                f"Keepout layer: {self._edit_layer}")

        # ============================ Mechanical 線描画 ============================
        # Protel99SE 流の Mechanical Layer (製造指示専用、配線判定に絡まない).
        # M キーで作成開始、Shift+M で対象 mech 層巡回 (mech1/2/3).
        # 用途例: mech1=外形補助、mech2=V カット、mech3=その他製造メモ.
        # 内部は Polygon(layer="mech?") として保持 (open/closed どちらもOK).
        def start_mech_create(self):
            if (self._poly_editor is not None
                    and self._edit_kind == "mech_new"):
                self.commit_mech_create(); return
            if self._reject_if_outline_editing("draw mechanical line"):
                return
            new_poly = Polygon(outline=[], layer=self._mech_layer, net="")
            self._mech_act.setText(
                f"Draw Mechanical Line (M) — ON [{self._mech_layer}]")
            self._begin_poly_edit(
                "mech_new", PolygonAdapter(new_poly), target=new_poly,
                status_msg=(f"Mechanical line [{self._mech_layer}]: "
                            "click to add vertex / double-click to commit / "
                            "Shift+M to cycle layer / Esc to cancel"))

        def commit_mech_create(self):
            if self._poly_editor is None or self._edit_kind != "mech_new":
                return
            poly = self._edit_target
            wrote = self._end_poly_edit()
            self._mech_act.setText("Draw Mechanical Line (M)")
            if wrote and poly is not None and len(poly.outline) >= 2:
                # 自動で閉じない (Protel 流儀: 閉じたい時は開始点を再クリック)
                poly.closed = False
                self.board.add(poly)
                self._rebuild_scene_after_edit()
                self._history.record("mech_create",
                                     vertices=len(poly.outline), layer=poly.layer)
                self.statusBar().showMessage(
                    f"Mech: {len(poly.outline)} vertices / line / layer {poly.layer}")
            else:
                self.statusBar().showMessage("Mech: discarded (fewer than 2 vertices)")

        def cancel_mech_create(self):
            if self._poly_editor is None:
                return
            self._poly_editor.cancel()
            self._poly_editor = None
            self._edit_kind = None
            self._edit_target = None
            self.view.set_edit_mode(False)
            self._mech_act.setText("Draw Mechanical Line (M)")
            scene = self.view.scene()
            if scene is not None:
                clear_outline_edit_handles(scene)
            self.statusBar().showMessage("Mech line: cancelled")

        def cycle_mech_layer(self):
            """Mechanical の対象層を順送り (mech1 → mech2 → mech3)."""
            order = ["mech1", "mech2", "mech3"]
            try:
                i = order.index(self._mech_layer)
            except ValueError:
                i = 0
            self._mech_layer = order[(i + 1) % len(order)]
            if (self._poly_editor is not None
                    and self._edit_kind == "mech_new"
                    and self._edit_target is not None):
                self._edit_target.layer = self._mech_layer
                self._mech_act.setText(
                    f"Draw Mechanical Line (M) — ON [{self._mech_layer}]")
            self.statusBar().showMessage(
                f"Mech layer: {self._mech_layer}")

        # --- イベント (kind に応じて挙動を分岐) ---
        def _refresh_edit_handles(self, *, drag_vertex=-1):
            scene = self.view.scene()
            if scene is None or self._poly_editor is None:
                return
            v = self._poly_editor.vertices
            # set_outline_edit_handles も内部で clear するため、handles を先に呼んで
            # その後に preview を加える順にしないと preview が即消える.
            set_outline_edit_handles(scene, v,
                                     highlight_vertex=(
                                         drag_vertex if drag_vertex >= 0
                                         else self._edit_selected_vertex))
            # keepout_new (新規作成中) は閉じる辺を描かず、最後の頂点 → カーソル
            # に 1 本だけラバーバンド線を出す (Protel99SE Place>Track 風)。
            # 既存の outline / polygon_edit は閉じた多角形として描画.
            is_new = (self._edit_kind in
                       ("keepout_new", "outline_new", "mech_new"))
            cur = self._cursor_nm if (is_new and len(v) >= 1) else None
            set_outline_edit_preview(scene, v, closed=not is_new, cursor=cur)

        def _on_edit_double_click(self, xy):
            """編集モード中の左ダブルクリック.

            - outline_new / keepout_new (新規作成中): その場で確定
              (Protel99SE Place>Track 流: ダブルクリックで終端)
            - outline / polygon_edit (既存編集中): 最寄り辺の寸法ダイアログ

            ダブルクリックは最初の click で頂点が 1 つ追加され (重複は無視),
            2 回目で本ハンドラが呼ばれる流れになるので、自然なクリック感で
            「最後の頂点を打って終端」が成立する."""
            ed = self._poly_editor
            if ed is None:
                return
            # 新規作成モードはダブルクリック = 確定
            if self._edit_kind == "outline_new":
                self.commit_outline_new()
                return
            if self._edit_kind == "keepout_new":
                self.commit_keepout_create()
                return
            if self._edit_kind == "mech_new":
                self.commit_mech_create()
                return
            from PySide6.QtWidgets import QDialog
            from .edge_dim import nearest_edge, edge_endpoints
            from .edge_dim_dialog import EdgeDimDialog
            verts = ed.vertices
            if len(verts) < 2:
                self.statusBar().showMessage(
                    "Dimension dialog: fewer than 2 vertices in editor")
                return
            i, d2 = nearest_edge(verts, xy)
            if i is None:
                return
            # しきい値: 編集ヒット半径 × 5 程度 (= 2mm)。離れすぎたクリックは無視。
            threshold_nm2 = (self._edit_hit_radius_nm * 5) ** 2
            if d2 > threshold_nm2:
                self.statusBar().showMessage(
                    "Dimension dialog: too far from any edge (double-click closer)")
                return
            p1, p2 = edge_endpoints(verts, i)
            dlg = EdgeDimDialog(p1, p2, parent=self, unit=self._unit)
            if dlg.exec() != QDialog.Accepted:
                return
            new_p1, new_p2 = dlg.values()
            # 辺 i は頂点 i と i+1 (mod n)。両端をそのまま置換 (snap せず確定値で)。
            n = len(verts)
            # PolygonEditor.move_vertex は snap_to_grid を掛けるが、ユーザの
            # 指定したきっちりした値を保持したいので、内部リストを直接書き換える
            # (snap で 0.1mm 単位に丸めると mil で打った時に値が変わる)。
            v_new = list(verts)
            v_new[i % n] = (int(new_p1[0]), int(new_p1[1]))
            v_new[(i + 1) % n] = (int(new_p2[0]), int(new_p2[1]))
            ed._vertices = v_new
            ed._dirty = True
            self._refresh_edit_handles()
            self.statusBar().showMessage(
                f"Edge {i}: dimension updated ({new_p1} → {new_p2})")

        def _on_edit_press(self, xy):
            ed = self._poly_editor
            if ed is None:
                return
            # 頂点ヒット → ドラッグ開始
            i = ed.hit_test_vertex(xy, self._edit_hit_radius_nm)
            if i is not None:
                ed.start_drag(i)
                self._edit_drag_active = True
                self._edit_selected_vertex = i
                self._refresh_edit_handles(drag_vertex=i)
                return
            # 辺中点ヒット → 挿入してドラッグ
            h = ed.hit_test_edge(xy, self._edit_hit_radius_nm)
            if h is not None:
                edge_i, _proj = h
                a = ed.vertices[edge_i]
                b = ed.vertices[(edge_i + 1) % len(ed.vertices)]
                mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
                new_i = ed.insert_vertex(edge_i, mid)
                self._edit_selected_vertex = new_i
                ed.start_drag(new_i)
                self._edit_drag_active = True
                self._refresh_edit_handles(drag_vertex=new_i)
                return
            # 空クリック: 新規作成モード時のみ末尾に頂点追加
            if self._edit_kind in ("keepout_new", "outline_new", "mech_new"):
                new_i = ed.add_vertex(xy)
                self._edit_selected_vertex = new_i
                self._refresh_edit_handles()

        def _on_edit_move(self, xy):
            ed = self._poly_editor
            if ed is None or not self._edit_drag_active:
                return
            ed.update_drag(xy)
            self._refresh_edit_handles(drag_vertex=self._edit_selected_vertex)

        def _on_edit_release(self, xy):
            ed = self._poly_editor
            if ed is None or not self._edit_drag_active:
                return
            ed.commit_drag()
            self._edit_drag_active = False
            self._refresh_edit_handles()

        def _on_edit_delete(self):
            ed = self._poly_editor
            if ed is None or self._edit_selected_vertex < 0:
                return
            ok = ed.delete_vertex(self._edit_selected_vertex)
            if not ok:
                self.statusBar().showMessage(
                    "Edit: cannot remove (would leave fewer than 3 vertices)")
                return
            self._edit_selected_vertex = max(-1, self._edit_selected_vertex - 1)
            self._refresh_edit_handles()

        def on_escape(self):
            """Esc: 編集 > 配置 > 選択 > DRC マーカーの優先順で 1 段ずつ解除.
            最も能動的な状態 (=多角形編集) を最初に取消し、最後に「飾り」の
            選択ハイライトや DRC マーカーを片付ける."""
            if self._poly_editor is not None:
                if self._edit_kind == "outline":
                    self.cancel_outline_edit()
                elif self._edit_kind == "outline_new":
                    self.cancel_outline_new()
                elif self._edit_kind == "keepout_new":
                    self.cancel_keepout_create()
                elif self._edit_kind == "mech_new":
                    self.cancel_mech_create()
                else:
                    # 未知 edit_kind でも editor は確実に閉じる (将来 polygon_edit 等)
                    self._end_poly_edit()
                return
            if self._comp_template is not None:
                self.end_place_component()
                return
            if self._hole_place_mode:
                self.toggle_place_hole()
                return
            if self._selected_comps:
                self.clear_selection()
                return
            self.clear_selection_visuals()

        def _on_enter(self):
            """Enter: 編集中なら確定。それ以外は無視。
            未知 edit_kind でも editor を閉じる (将来 polygon_edit
            を実装した時に enter/esc 不応答にならないよう preemptive 防御)."""
            if self._poly_editor is None:
                return
            if self._edit_kind == "outline":
                self.commit_outline_edit()
            elif self._edit_kind == "outline_new":
                self.commit_outline_new()
            elif self._edit_kind == "keepout_new":
                self.commit_keepout_create()
            elif self._edit_kind == "mech_new":
                self.commit_mech_create()
            else:
                wrote = self._end_poly_edit()
                if wrote:
                    self._rebuild_scene_after_edit()

        # ----------------------------- 単位 & 座標 ---------------------------
        def toggle_unit(self):
            self._unit = "mm" if self._unit == "mil" else "mil"
            self._update_coord_label()
            self.statusBar().showMessage(f"Display unit: {self._unit}")

        def _on_cursor(self, xy):
            self._cursor_nm = xy
            self._update_coord_label()
            # 新規作成モード中はラバーバンド (最後の頂点 → カーソル) を更新.
            # 頂点が 1 つ以上ある場合のみ意味があるので無駄な再描画を避ける.
            if (self._edit_kind in
                    ("keepout_new", "outline_new", "mech_new")
                    and self._poly_editor is not None
                    and len(self._poly_editor.vertices) >= 1):
                self._refresh_edit_handles()

        def _update_coord_label(self):
            x, y = self._cursor_nm
            if self._unit == "mm":
                self._coord_label.setText(
                    f" X {from_internal(x, 'mm'):+.3f}mm  "
                    f"Y {from_internal(y, 'mm'):+.3f}mm  [Q] ")
            else:
                self._coord_label.setText(
                    f" X {from_internal(x, 'mil'):+.1f}mil  "
                    f"Y {from_internal(y, 'mil'):+.1f}mil  [Q] ")

        def toggle_layer_panel(self):
            self._layer_dock.setVisible(not self._layer_dock.isVisible())

    return _MainWindow


# MainWindow をモジュール属性として公開（Qt 依存は呼び出し時に解決）
def MainWindow(path):
    return _make_window()(path)
