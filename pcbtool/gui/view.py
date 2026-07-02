"""gui.view — 基板キャンバス(QGraphicsView): パン/ズーム/フィット/クリック通知/編集ドラッグ.

公開API: BoardView
依存:     外部: PySide6
不変条件: ホイールでカーソル位置ズーム、ドラッグでパン。座標系は scene 任せ（Y反転は scene 側）。
          左クリックで `picked(item, (x_nm,y_nm))` を発火（座標は release 時の正確な値）。
          set_edit_mode(True) の間だけ `edit_press/edit_move/edit_release/delete_pressed`
          を発火（外形/keepout 等の編集モード用）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QLineF
from PySide6.QtGui import QPainter, QPen, QColor
from PySide6.QtWidgets import QGraphicsView

__all__ = ["BoardView"]


class BoardView(QGraphicsView):
    picked = Signal(object, object)      # (QGraphicsItem | None, (x_nm, y_nm))
    cursor_moved = Signal(object)        # (x_nm, y_nm)
    # 編集モード中 (set_edit_mode(True)) のドラッグイベントを上位に転送する。
    # 通常モード時は発火しない（picked/cursor_moved は従来通り）。
    edit_press = Signal(object)          # (x_nm, y_nm) シーン座標
    edit_move = Signal(object)
    edit_release = Signal(object)
    delete_pressed = Signal()            # Delete/BackSpace キー (編集モード用)
    # Protel99SE 流: Shift+左クリックで複数選択をトグル。
    shift_picked = Signal(object, object)   # (item, (x_nm,y_nm))
    # 選択中の部品の上で左ドラッグ開始 → まとめて移動するための転送。
    # `_is_drag_target` で MainWindow が「このアイテムは移動対象か」を判定する。
    drag_started = Signal(object)         # (x_nm, y_nm)
    drag_moved = Signal(object)
    drag_finished = Signal(object)
    # 左ボタンのダブルクリック (編集モード時に上位が寸法ダイアログ等を出す用途)
    double_clicked = Signal(object)       # (x_nm, y_nm)

    def __init__(self, scene=None):
        super().__init__(scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        # キー入力を受けるため StrongFocus（既定 NoFocus だと keyPressEvent が来ない）
        self.setFocusPolicy(Qt.StrongFocus)
        self._press_pos = None
        self._edit_mode = False
        self._shift_press = False
        self._drag_mode = False
        self._drag_pending = False        # 選択中部品上で押下したが移動未確定
        self._drag_pending_xy = None      # 押下時の板座標 (drag_started に渡す)
        # MainWindow が後から差し替える。「この位置/アイテム上を左クリックしたら
        # 移動ドラッグを開始する」かを返す。None / False ならドラッグしない。
        self._is_drag_target = lambda it, xy: False
        # 背景グリッド (Protel99SE 流 fine + coarse の独立 2 段).
        # 0 = OFF。MainWindow が set_visible_grid で渡す。
        self._grid_fine_nm = 0
        self._grid_coarse_nm = 0
        self._grid_style = "lines"   # "lines" or "dots"

    def set_drag_target_check(self, fn) -> None:
        """選択中部品のヒット判定関数を登録。
        fn(QGraphicsItem|None, (x_nm,y_nm)) -> bool."""
        self._is_drag_target = fn or (lambda it, xy: False)

    def cancel_drag(self) -> None:
        """ドラッグ中間状態を全リセット (シーン再構築時に呼ぶ).

        reload() / _rebuild_scene_after_edit() でシーンを差し替えても
        View 内部の _drag_mode/_drag_pending/_press_pos が残ると次のクリックが
        誤動作する。再構築直前にこれを呼んで状態を切る。"""
        self._drag_mode = False
        self._drag_pending = False
        self._drag_pending_xy = None
        self._press_pos = None

    def set_visible_grid(self, fine_nm: int = 0, coarse_nm: int = 0,
                         style: str = "lines") -> None:
        """Visible Grid を設定。Protel99SE 流 fine + coarse の独立 2 段.

        - fine_nm: 細グリッド間隔。0 で OFF
        - coarse_nm: 粗グリッド間隔。0 で OFF (両方 0 なら何も描かない)
        - style: 'lines' (線) or 'dots' (点)"""
        self._grid_fine_nm = max(0, int(fine_nm or 0))
        self._grid_coarse_nm = max(0, int(coarse_nm or 0))
        self._grid_style = style if style in ("lines", "dots") else "lines"
        self.viewport().update()

    # 旧 API 互換 (set_grid_nm) は coarse のみ設定とする
    def set_grid_nm(self, grid_nm: int) -> None:
        self.set_visible_grid(0, int(grid_nm or 0), self._grid_style)

    # --- 背景グリッド --------------------------------------------------------
    # 重要: シーン背景は dark (#10131a). 白寄りの色を使うと「明るい線」になって
    # 主張が強くなる。薄く溶け込ませたければ BG に近い暗色で、僅かに上に
    # 振ったトーン (fine は更に控えめ).
    # BG = #10131a = rgb(16,19,26)
    _G_FINE = QColor(26, 30, 40)       # +10 程度: 殆ど見えない
    _G_COARSE = QColor(38, 44, 56)     # +22 程度: 構造把握には十分

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        if not self._grid_fine_nm and not self._grid_coarse_nm:
            return
        # RenderHint やペン状態を他フェーズ (items/foreground) に波及させないよう
        # save/restore で局所化 (hygiene 改善).
        painter.save()
        try:
            from PySide6.QtGui import QPainter as _QP
            painter.setRenderHint(_QP.Antialiasing, False)
            px_per_nm = self.transform().m11()
            fine = self._grid_fine_nm
            coarse = self._grid_coarse_nm
            if fine and fine * abs(px_per_nm) < 4:
                fine = 0
            if coarse and coarse * abs(px_per_nm) < 4:
                coarse = 0
            if not fine and not coarse:
                return
            if self._grid_style == "dots":
                self._draw_dots(painter, rect, fine, coarse)
            else:
                self._draw_lines(painter, rect, fine, coarse)
        finally:
            painter.restore()

    def _draw_lines(self, painter, rect, fine, coarse):
        pen_fine = QPen(self._G_FINE, 0); pen_fine.setCosmetic(True)
        pen_coarse = QPen(self._G_COARSE, 0); pen_coarse.setCosmetic(True)
        # fine は coarse の倍数で重なる場合があるので、まず fine を全部描いてから
        # coarse で上書きする (coarse の方が濃いので最後に描く)。
        for step, pen in ((fine, pen_fine), (coarse, pen_coarse)):
            if not step:
                continue
            lines = []
            x = int(rect.left() // step) * step
            while x <= rect.right():
                lines.append(QLineF(x, rect.top(), x, rect.bottom()))
                x += step
            y = int(rect.top() // step) * step
            while y <= rect.bottom():
                lines.append(QLineF(rect.left(), y, rect.right(), y))
                y += step
            painter.setPen(pen); painter.drawLines(lines)

    def _draw_dots(self, painter, rect, fine, coarse):
        from PySide6.QtCore import QPointF
        pen_fine = QPen(self._G_FINE, 2); pen_fine.setCosmetic(True)
        pen_coarse = QPen(self._G_COARSE, 3); pen_coarse.setCosmetic(True)
        for step, pen in ((fine, pen_fine), (coarse, pen_coarse)):
            if not step:
                continue
            pts = []
            x = int(rect.left() // step) * step
            while x <= rect.right():
                y = int(rect.top() // step) * step
                while y <= rect.bottom():
                    pts.append(QPointF(x, y))
                    y += step
                x += step
            painter.setPen(pen); painter.drawPoints(pts)

    def set_edit_mode(self, on: bool) -> None:
        """編集モード中は ScrollHandDrag を無効化し、ドラッグを上位に転送する。

        on=False に戻したときは通常モードに復帰 (ScrollHandDrag 再開)。"""
        self._edit_mode = bool(on)
        self.setDragMode(QGraphicsView.NoDrag if on else
                         QGraphicsView.ScrollHandDrag)

    def wheelEvent(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def fit(self):
        if self.scene() and not self.scene().itemsBoundingRect().isNull():
            self.fitInView(self.scene().itemsBoundingRect().adjusted(
                -2_000_000, -2_000_000, 2_000_000, 2_000_000), Qt.KeepAspectRatio)

    # --- マウス --------------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()
            if self._edit_mode:
                # 編集モード: ドラッグ開始候補として上位に通知（pick はしない）。
                sp = self.mapToScene(e.position().toPoint())
                self.edit_press.emit((int(sp.x()), int(-sp.y())))
                e.accept()
                return
            # Shift+左クリック: 後で release 時に shift_picked を発火する候補。
            # ScrollHandDrag を抑止するため accept しておく。
            if e.modifiers() & Qt.ShiftModifier:
                self._shift_press = True
                e.accept()
                return
            # 選択中部品上での左ドラッグ → 移動モード開始候補.
            # 仕様: press 時は「候補」だけ覚え、4px 以上動いた瞬間に drag_started.
            # こうしないと選択中部品をただクリックしただけで drag に食われ、
            # 通常 pick (Inspector 更新) が発火しなくなる。
            sp = self.mapToScene(e.position().toPoint())
            it = self._top_hit(sp)
            xy_nm = (int(sp.x()), int(-sp.y()))
            if self._is_drag_target(it, xy_nm):
                self._drag_pending = True
                self._drag_pending_xy = xy_nm
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        # シーン座標(nm)を上位に通知（Y は scene 側で反転表示なので Y を反転して返す）
        sp = self.mapToScene(e.position().toPoint())
        xy_nm = (int(sp.x()), int(-sp.y()))
        self.cursor_moved.emit(xy_nm)
        # ドラッグ pending → 4px 以上動いたら本ドラッグ開始
        if (self._drag_pending and (e.buttons() & Qt.LeftButton)
                and self._press_pos is not None
                and (e.position().toPoint() - self._press_pos
                     ).manhattanLength() >= 4):
            self._drag_mode = True
            self._drag_pending = False
            start_xy = self._drag_pending_xy or xy_nm
            self.drag_started.emit(start_xy)
        if self._drag_mode and (e.buttons() & Qt.LeftButton):
            self.drag_moved.emit(xy_nm)
            e.accept()
            return
        if self._edit_mode and (e.buttons() & Qt.LeftButton):
            # 編集モードでドラッグ中の連続通知
            self.edit_move.emit(xy_nm)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drag_mode:
            sp = self.mapToScene(e.position().toPoint())
            self.drag_finished.emit((int(sp.x()), int(-sp.y())))
            self._drag_mode = False
            self._drag_pending = False
            self._drag_pending_xy = None
            self._press_pos = None
            e.accept()
            return
        # ドラッグ候補のまま閾値未満で離した → 通常 pick として処理
        if e.button() == Qt.LeftButton and self._drag_pending:
            self._drag_pending = False
            self._drag_pending_xy = None
            # 通常 pick の経路 (下のロジック) に落とす
        if e.button() == Qt.LeftButton and self._shift_press:
            # 短距離なら shift_picked を発火 (長距離ドラッグは無視)
            if (self._press_pos is not None and
                    (e.position().toPoint()
                     - self._press_pos).manhattanLength() < 4):
                sp = self.mapToScene(e.position().toPoint())
                it = self._top_hit(sp)
                xy_nm = (int(sp.x()), int(-sp.y()))
                self.shift_picked.emit(it, xy_nm)
            self._shift_press = False
            self._press_pos = None
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._edit_mode:
            sp = self.mapToScene(e.position().toPoint())
            self.edit_release.emit((int(sp.x()), int(-sp.y())))
            self._press_pos = None
            e.accept()
            return
        # ドラッグ判定: 4px 以内に収まっていれば「クリック」として pick を出す。
        # 座標は release 時点の scene 位置を直接計算する（mouseMove 履歴に依存しない）。
        if (e.button() == Qt.LeftButton and self._press_pos is not None and
                (e.position().toPoint() - self._press_pos).manhattanLength() < 4):
            sp = self.mapToScene(e.position().toPoint())
            it = self._top_hit(sp)
            xy_nm = (int(sp.x()), int(-sp.y()))
            self.picked.emit(it, xy_nm)
        self._press_pos = None
        super().mouseReleaseEvent(e)

    def _top_hit(self, sp):
        """シーン座標 sp で最上位の "意味のある" アイテムを返す。

        kind が '_' で始まるアイテムをスキップする（補助種別の例:
          _hole / _outline / _ratsnest / _highlight / _drc / _preview）。
        これにより THT パッドやビア中央の穴がクリックを奪う問題を避けつつ、
        layer が `_via` のビア本体は kind='via' なので正しくクリック可能になる。"""
        for it in self.items(self.mapFromScene(sp)):
            kind = it.data(3)
            if isinstance(kind, str) and kind.startswith("_"):
                continue
            return it
        return None

    def mouseDoubleClickEvent(self, e):
        # 編集モード中の左ダブルクリックを上位 (寸法ダイアログ用) へ転送。
        # 通常モードでは Qt の既定挙動 (アイテム選択など) を維持。
        if e.button() == Qt.LeftButton and self._edit_mode:
            sp = self.mapToScene(e.position().toPoint())
            self.double_clicked.emit((int(sp.x()), int(-sp.y())))
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    # --- キー: 編集モード時は Delete/BackSpace を上位へ転送 -------------------
    def keyPressEvent(self, e):
        if self._edit_mode and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_pressed.emit()
            e.accept()
            return
        super().keyPressEvent(e)

    # --- ズーム/パン API（キーバインドから使用） ------------------------------
    def zoom_at_cursor(self, factor: float) -> None:
        # AnchorUnderMouse によりカーソル下が固定点になる
        self.scale(factor, factor)

    def pan_to_cursor(self) -> None:
        """カーソル位置をビュー中央へ。"""
        from PySide6.QtGui import QCursor
        sp = self.mapToScene(self.mapFromGlobal(QCursor.pos()))
        self.centerOn(sp)
