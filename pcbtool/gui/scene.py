"""gui.scene — Board を QGraphicsScene へ描画（種別ディスパッチ）.

公開API: build_scene, RENDERERS, renderer, set_layer_visible, scene_layers,
         add_item, rebuild_ratsnest, remove_ratsnest_for,
         add_drc_markers, clear_drc_markers,
         set_outline_edit_handles, clear_outline_edit_handles,
         set_outline_edit_preview, item_entity
依存:     pcb(Board/objects/layers/routing), core(geometry), gui.colors, 外部: PySide6
不変条件: 内部単位(nm)のまま載せ、表示は Y 反転(基板=上向き)。各 QGraphicsItem は
              data(0) = レイヤ名 ("_outline"/"_ratsnest"/"_via"/"_drc" など '_' 始まりは補助)
              data(2) = ネット名（無ければ ""）
              data(3) = オブジェクト種別 ("track"/"via"/"pad"/"arc"/... または "_aux")
          補助表示はユーザのレイヤ一覧から除外する(scene_layers の既定)。
          新プリミティブ対応 = `@renderer("kind")` で関数を追加するだけ
          （build_scene 本体や RENDERERS の中身は触らない）。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPen, QBrush, QColor, QPainterPath, QPolygonF, QTransform
from PySide6.QtWidgets import (
    QGraphicsScene, QGraphicsEllipseItem, QGraphicsLineItem,
    QGraphicsRectItem, QGraphicsPathItem, QGraphicsPolygonItem,
)

from ..pcb import ratsnest, LayerType
from .colors import layer_color, RATSNEST, OUTLINE, HOLE, BG

__all__ = ["build_scene", "RENDERERS", "renderer",
           "set_layer_visible", "scene_layers",
           "add_item", "rebuild_ratsnest", "remove_ratsnest_for",
           "add_drc_markers", "clear_drc_markers",
           "set_outline_edit_handles", "clear_outline_edit_handles",
           "set_outline_edit_preview",
           "item_entity",
           "set_selection_outlines", "clear_selection_outlines"]

RENDERERS = {}                       # kind -> fn(scene, obj, board)
_Z = {"copper": 10, "pad": 30, "hole": 31, "silk": 40,
      "outline": 50, "ratsnest": 60, "highlight": 70, "drc": 80, "preview": 90,
      "edit_handle": 95}

# Qt.UserRole 起点のデータキー。Qt は data(0..) で読める。
_K_LAYER = 0
_K_RATSNEST_KEY = 1
_K_NET = 2
_K_KIND = 3
_K_DESC = 4              # 既存: "U1.3" などのピン名
_K_ENTITY = 5            # 元 Board オブジェクト参照。pad は (component, pad) タプル
# Protel99SE 流の「選択中」処理用。_K_COMPONENT は ComponentInst が描いた pad/silk
# アイテムに自動的に貼られる「親部品」参照。選択ハイライト/ドラッグ移動はこれで
# 「同じ部品に属するアイテム群」を列挙する。
_K_COMPONENT = 6
_K_SAVED_PEN = 7         # 黄色塗り前の元 QPen (選択解除で復元)
_K_SAVED_BRUSH = 8       # 〃 元 QBrush
_K_SAVED_POS = 9         # ドラッグ前の元位置 (QPointF)


def renderer(kind):
    def deco(fn):
        RENDERERS[kind] = fn
        return fn
    return deco


def P(x, y) -> QPointF:
    """nm 座標を Y 反転して Qt シーン座標へ。"""
    return QPointF(float(x), float(-y))


# 「いまレンダリング中の親 ComponentInst」。_r_component が描画前にセットし、
# 終了時に元に戻す。_tag() が見て data(_K_COMPONENT) を貼る。
# 単一スレッド (Qt メインループ) 前提なのでグローバルで十分。
_current_parent_comp = None


def _tag(item, layer, z_key, *, net: str = "", kind: str = "_aux",
         entity=None):
    item.setData(_K_LAYER, layer)
    item.setData(_K_NET, net or "")
    item.setData(_K_KIND, kind)
    if entity is not None:
        item.setData(_K_ENTITY, entity)
    if _current_parent_comp is not None:
        # 部品レンダリング中に作られたアイテムには親を貼る (選択/移動用)
        item.setData(_K_COMPONENT, _current_parent_comp)
    item.setZValue(_Z.get(z_key, 0))
    return item


def _line(scene, a, b, width, color, layer, z="copper", cosmetic=False,
          *, net: str = "", kind: str = "_aux", entity=None):
    it = QGraphicsLineItem(a.x(), a.y(), b.x(), b.y())
    pen = QPen(color, 0 if cosmetic else max(1, width))
    pen.setCapStyle(Qt.RoundCap)
    pen.setCosmetic(cosmetic)
    it.setPen(pen)
    scene.addItem(_tag(it, layer, z, net=net, kind=kind, entity=entity))
    return it


def _disc(scene, cx, cy, dia, color, layer, z, hole=0,
          *, net: str = "", kind: str = "_aux", entity=None):
    r = dia / 2.0
    it = QGraphicsEllipseItem(cx - r, cy - r, dia, dia)
    it.setPen(QPen(Qt.NoPen)); it.setBrush(QBrush(color))
    scene.addItem(_tag(it, layer, z, net=net, kind=kind, entity=entity))
    if hole > 0:
        hr = hole / 2.0
        h = QGraphicsEllipseItem(cx - hr, cy - hr, hole, hole)
        h.setPen(QPen(Qt.NoPen)); h.setBrush(QBrush(HOLE))
        scene.addItem(_tag(h, layer, "hole", kind="_hole"))


# ----------------------------- 各プリミティブ ------------------------------
@renderer("track")
def _r_track(scene, o, board):
    _line(scene, P(*o.start), P(*o.end), o.width, layer_color(o.layer), o.layer,
          net=o.net, kind="track", entity=o)


@renderer("via")
def _r_via(scene, o, board):
    # ビアは複数層を貫通するので、特定銅箔層のトグルで消えないよう
    # 補助タグ "_via" を付ける（scene_layers の既定からは除外される）。
    p = P(*o.at)
    _disc(scene, p.x(), p.y(), o.diameter or 600000, QColor("#cfcf60"),
          "_via", "pad", hole=o.hole, net=o.net, kind="via", entity=o)


def _layer_z(board, layer_name):
    lay = board.stack.layer(layer_name) if board is not None else None
    return "copper" if (lay and lay.type == LayerType.COPPER) else "silk"


@renderer("arc")
def _r_arc(scene, o, board):
    c = P(*o.center); r = o.radius
    path = QPainterPath()
    rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
    # Y 反転済みなので角度は時計回り補正（-角度）
    path.arcMoveTo(rect, -o.start_angle)
    path.arcTo(rect, -o.start_angle, -(o.end_angle - o.start_angle))
    it = QGraphicsPathItem(path)
    pen = QPen(layer_color(o.layer), max(1, o.width))
    pen.setCapStyle(Qt.RoundCap)
    it.setPen(pen)
    scene.addItem(_tag(it, o.layer, _layer_z(board, o.layer), kind="arc"))


@renderer("fill")
def _r_fill(scene, o, board):
    a = P(*o.p1); b = P(*o.p2)
    it = QGraphicsRectItem(QRectF(a, b).normalized())
    it.setPen(QPen(Qt.NoPen)); it.setBrush(QBrush(layer_color(o.layer)))
    scene.addItem(_tag(it, o.layer, "copper", net=o.net, kind="fill"))


@renderer("polygon")
def _r_polygon(scene, o, board):
    if len(o.outline) < 2:
        return
    closed = bool(getattr(o, "closed", True)) and len(o.outline) >= 3
    if not closed:
        # 開いた折れ線として描画 (Mechanical / 装飾用)。塗らない.
        path = QPainterPath()
        first = True
        for p in o.outline:
            qp = P(*p)
            if first:
                path.moveTo(qp); first = False
            else:
                path.lineTo(qp)
        it = QGraphicsPathItem(path)
        pen = QPen(layer_color(o.layer), 0); pen.setCosmetic(True)
        pen.setCapStyle(Qt.RoundCap)
        it.setPen(pen); it.setBrush(QBrush(Qt.NoBrush))
        scene.addItem(_tag(it, o.layer, _layer_z(board, o.layer),
                           net=o.net, kind="polygon"))
        return
    # holes があるベタは QPainterPath で外輪+内輪を合成 (奇遠なし=既定で抜き).
    # QPainterPath.addPolygon() はサブパスを自動で閉じないので、各サブパス毎に
    # closeSubpath() を呼ぶ (最後の closeSubpath だけでは最終 hole の
    # みが閉じて外輪/他 hole が開いたままになる)。
    path = QPainterPath()
    path.addPolygon(QPolygonF([P(*p) for p in o.outline]))
    path.closeSubpath()
    for h in getattr(o, "holes", ()) or ():
        if len(h) >= 3:
            path.addPolygon(QPolygonF([P(*p) for p in h]))
            path.closeSubpath()
    it = QGraphicsPathItem(path)
    # ベタ塗りは COPPER 層のみ (ground pour 等). KEEPOUT / MECHANICAL / SILK は
    # 輪郭線のみで描く (外形と同じ扱い). 塗りを残すと「三角形ベタ」になる.
    lay = board.stack.layer(o.layer) if board is not None else None
    is_copper = (lay is not None and lay.type == LayerType.COPPER)
    if is_copper:
        col = QColor(layer_color(o.layer)); col.setAlpha(120)
        it.setBrush(QBrush(col))
    else:
        it.setBrush(QBrush(Qt.NoBrush))
    it.setPen(QPen(layer_color(o.layer), 0))
    # z は layer 種別に応じて選ぶ（silk 層なら "silk"、それ以外は "copper"）
    scene.addItem(_tag(it, o.layer, _layer_z(board, o.layer),
                       net=o.net, kind="polygon"))


def _pad(scene, world, size, shape, hole, layer, rot=0, *,
         net: str = "", desc: str = "", entity=None):
    cx, cy = world.x(), world.y()
    w, h = size
    col = layer_color(layer)
    sval = getattr(shape, "value", shape)
    if sval == "round":                            # 円 or 楕円(オーバル)
        it = QGraphicsEllipseItem(cx - w / 2.0, cy - h / 2.0, w, h)
    elif sval == "oct":                            # 八角形（近似）
        import math
        a = min(w, h) / 2.0
        d = a * (math.sqrt(2) - 1)                # 角を落とす量
        hx, hy = w / 2.0, h / 2.0
        poly = QPolygonF([QPointF(cx - hx + d, cy - hy),
                          QPointF(cx + hx - d, cy - hy),
                          QPointF(cx + hx, cy - hy + d),
                          QPointF(cx + hx, cy + hy - d),
                          QPointF(cx + hx - d, cy + hy),
                          QPointF(cx - hx + d, cy + hy),
                          QPointF(cx - hx, cy + hy - d),
                          QPointF(cx - hx, cy - hy + d)])
        it = QGraphicsPolygonItem(poly)
    else:                                          # 既定: rect
        it = QGraphicsRectItem(cx - w / 2.0, cy - h / 2.0, w, h)
    it.setPen(QPen(Qt.NoPen))
    it.setBrush(QBrush(col))
    if rot:
        it.setTransformOriginPoint(cx, cy)
        it.setRotation(-rot)
    scene.addItem(_tag(it, layer, "pad", net=net, kind="pad", entity=entity))
    # data(4) にパッド説明 (例 "U1.3") を保持 → クリックで素性を表示できる
    if desc:
        it.setData(_K_DESC, desc)
    if hole > 0:
        _disc(scene, cx, cy, hole, HOLE, layer, "hole", kind="_hole")


@renderer("pad")
def _r_pad(scene, o, board):                       # トップレベルの素 Pad（稀）
    _pad(scene, P(*o.at), tuple(o.size), o.shape, o.hole, o.layer, o.rotation,
         net=o.net, desc=o.name, entity=o)


_SIDE_FLIP = {"top": "bottom", "bottom": "top"}


@renderer("component")
def _r_component(scene, o, board):
    """部品 1 つを描画。pad と silk 由来の全アイテムには、_tag 経由で
    data(_K_COMPONENT) = o が自動で貼られる (parent-context 方式)。
    scene.items() の id() diff は PySide6 (Shiboken) のラッパー寿命に依存して
    壊れうるので避けた。"""
    global _current_parent_comp
    prev = _current_parent_comp
    _current_parent_comp = o
    try:
        is_bottom = (o.side == "bottom")
        for pad in o.pads:
            w = o.pad_world(pad)                   # 部品姿勢を反映した実座標
            # bottom 配置時は SMD pad の層を反転 (top → bottom)。multi (THT) は不変。
            # autoroute の _pad_layers と同じ規則を維持し、描画と配線判定を一致させる。
            eff_layer = pad.layer
            if is_bottom and pad.layer != "multi":
                eff_layer = _SIDE_FLIP.get(pad.layer, pad.layer)
            # pad の entity は (component, pad) タプル: Inspector が「親部品 + ピン」を扱える
            _pad(scene, P(*w), tuple(pad.size), pad.shape, pad.hole, eff_layer,
                 rot=(o.rotation + pad.rotation),
                 net=pad.net, desc=f"{o.designator}.{pad.name}",
                 entity=(o, pad))
        # シルク（部品ローカル → ワールド変換 + Text の placeholder 置換）
        for s in getattr(o, "silk", ()):
            sw = _silk_world(s, o)
            if sw is None:
                continue
            fn = RENDERERS.get(getattr(sw, "KIND", None))
            if fn:
                fn(scene, sw, board)
    finally:
        _current_parent_comp = prev


def _silk_layer(local_layer: str, side: str) -> str:
    """部品 side に応じて silk 層を反転（bottom 部品は top_silk → bottom_silk）。"""
    if side != "bottom":
        return local_layer
    flip = {"top_silk": "bottom_silk", "bottom_silk": "top_silk",
            "top": "bottom", "bottom": "top"}
    return flip.get(local_layer, local_layer)


def _silk_world(silk_obj, comp):
    """部品ローカルのシルク → ワールド座標の新インスタンス。

    Track/Arc/Text/Polygon に対応。それ以外は None（無視）。
    Text の `{REF}` `{VAL}` は comp.designator / comp.value で置換。

    bottom 部品 (mirror=True) の角度処理:
      - `core.transform()` は X 反転 (x = -x) すなわち Y 軸対称ミラー。
      - 任意のローカル方向角 θ は、Y 軸ミラー後に (180 - θ) になる
        （読み方向ベクトル (cosθ, sinθ) → (-cosθ, sinθ) = (cos(180-θ), sin(180-θ))）。
      - **まずローカル角に 180-θ を適用してから** component.rotation を加算する。
        （加算後に 180-θ を掛けると component の回転まで逆向きに反映されてしまう）
      - Arc は方向性を持つので、ミラー時に start/end を swap し各々 180-θ を適用。
      - 角度の modulo は最後の Text のみ（描画用）。Arc は (end-start) を sweep として
        使うので modulo を掛けると full-circle (0→360) が 0→0 に潰れてしまう（バグ）。"""
    from ..core import transform
    from ..pcb import Track, Arc, Text, Polygon
    mirror = (comp.side == "bottom")

    def w(p):
        return transform(p, comp.at, comp.rotation, mirror)

    layer = _silk_layer(getattr(silk_obj, "layer", "top_silk"), comp.side)

    if isinstance(silk_obj, Track):
        return Track(start=w(silk_obj.start), end=w(silk_obj.end),
                     width=silk_obj.width, layer=layer, net="")

    if isinstance(silk_obj, Arc):
        sa, ea = silk_obj.start_angle, silk_obj.end_angle
        if mirror:
            # Y 軸ミラー: 各角度 θ → 180-θ、方向反転するので swap
            sa, ea = 180 - ea, 180 - sa
        # ea/sa を個別に modulo すると 360° sweep (全円) が 0° に潰れるため、
        # ここでは modulo しない。レンダラ側が (ea - sa) を sweep 量として扱う。
        return Arc(center=w(silk_obj.center), radius=silk_obj.radius,
                   start_angle=sa + comp.rotation,
                   end_angle=ea + comp.rotation,
                   width=silk_obj.width, layer=layer)

    if isinstance(silk_obj, Text):
        text = (silk_obj.text or "")\
            .replace("{REF}", comp.designator or "")\
            .replace("{VAL}", comp.value or "")
        rot = silk_obj.rotation
        if mirror:
            rot = 180 - rot                       # ローカル角に先にミラー適用
        rot = (rot + comp.rotation) % 360         # 表示用なので 0..359 に収める
        return Text(text=text, at=w(silk_obj.at), height=silk_obj.height,
                    layer=layer, rotation=rot)

    if isinstance(silk_obj, Polygon):
        # 元の Polygon が closed=False (開いた折れ線) や holes を
        # 持っていても、Polygon(...) の既定 (closed=True, holes=[]) に戻って
        # しまい、開いたシルク線が塗り潰されたり穴が消えたりする。
        return Polygon(
            outline=[w(p) for p in silk_obj.outline],
            holes=[[w(p) for p in ring] for ring in getattr(silk_obj, "holes", [])],
            closed=getattr(silk_obj, "closed", True),
            layer=layer, net="")
    return None


@renderer("text")
def _r_text(scene, o, board):
    """テキストを描く。サイズはシーン単位 (nm) を直接使う。

    Qt のフォント pixelSize は上限が小さい（数百〜数千）ため、基準フォントを
    100 px に固定し、`o.height / 100` の倍率を transform スケールで掛ける。
    Y 反転は不要（Qt は text のローカル Y+ を「下」として扱い、シーン全体の Y
    反転をそのまま継承するため、scale(1,-1) を掛けると text が上下＆鏡像化する）。
    回転は基板の慣習 (CCW+) を Qt の慣習 (CW+) に変換するため負号を付ける。"""
    from PySide6.QtWidgets import QGraphicsSimpleTextItem
    it = QGraphicsSimpleTextItem(o.text)
    it.setBrush(QBrush(layer_color(o.layer)))
    p = P(*o.at)
    it.setPos(p.x(), p.y())
    BASE_PX = 100
    if o.height:
        f = it.font(); f.setPixelSize(BASE_PX); it.setFont(f)
        scale = max(0.01, o.height / BASE_PX)
    else:
        scale = 1.0
    # Bottom 側のテキストは X 方向ミラー (基板上から透かして見た時に正像で読める
    # 向きが production 慣習)。ボトム配置のシルク文字が読めるまま
    # 表示されていたのを修正。
    is_bottom = "bottom" in (getattr(o, "layer", "") or "")
    sx = -scale if is_bottom else scale
    t = QTransform().scale(sx, scale)
    if getattr(o, "rotation", 0):
        t.rotate(-o.rotation)
    it.setTransform(t)
    scene.addItem(_tag(it, o.layer, _layer_z(board, o.layer), kind="text"))


# ------------------------------- 組み立て ---------------------------------
def build_scene(board) -> QGraphicsScene:
    scene = QGraphicsScene()
    scene.setBackgroundBrush(QBrush(BG))

    for o in board.objects:
        fn = RENDERERS.get(getattr(o, "KIND", None))
        if fn:
            fn(scene, o, board)

    # 基板外形 (線幅は board.outline_width; 0 なら cosmetic 1px).
    # 基板外形は定義上「閉じた境界」なので、頂点列が 3 点以上で末尾が始点と
    # 異なれば closeSubpath() で閉じる (Gerber edge_cuts の _write_outline_gerber
    # も同じ規約で出力している)。レビューでの修正。
    if len(board.outline) >= 2:
        w = int(getattr(board, "outline_width", 0) or 0)
        pen = QPen(OUTLINE, w if w > 0 else 0)
        if w <= 0:
            pen.setCosmetic(True)
        path = QPainterPath()
        first = True
        for p in board.outline:
            qp = P(*p)
            if first:
                path.moveTo(qp); first = False
            else:
                path.lineTo(qp)
        if len(board.outline) >= 3 and board.outline[0] != board.outline[-1]:
            path.closeSubpath()
        it = QGraphicsPathItem(path)
        it.setPen(pen); it.setBrush(QBrush(Qt.NoBrush))
        scene.addItem(_tag(it, "_outline", "outline", kind="_outline"))

    rebuild_ratsnest(scene, board)
    return scene


def _ratsnest_key(a, b):
    return frozenset((tuple(a), tuple(b)))


def rebuild_ratsnest(scene, board) -> None:
    """既存ラッツネスト線を消し、現在の未配線から引き直す。"""
    for it in list(scene.items()):
        if it.data(_K_LAYER) == "_ratsnest":
            scene.removeItem(it)
    for r in ratsnest(board):
        ln = _line(scene, P(*r.a), P(*r.b), 0, RATSNEST, "_ratsnest",
                   z="ratsnest", cosmetic=True, net=r.net, kind="_ratsnest")
        pen = ln.pen(); pen.setStyle(Qt.DashLine); ln.setPen(pen)
        ln.setData(_K_RATSNEST_KEY, _ratsnest_key(r.a, r.b))


def remove_ratsnest_for(scene, a, b) -> None:
    """端点 a-b に対応するラッツネスト線だけを消す（接続成立の瞬間用）。"""
    key = _ratsnest_key(a, b)
    for it in list(scene.items()):
        if it.data(_K_LAYER) == "_ratsnest" and it.data(_K_RATSNEST_KEY) == key:
            scene.removeItem(it)


def add_item(scene, obj, board, *, update_ratsnest: bool = False) -> None:
    """1オブジェクトを既存シーンへ増分追加（ライブ配線用）。

    update_ratsnest=True なら追加後にラッツネストも引き直す（汎用安全版・低頻度向け）。
    ライブ配線では呼び出し側が `remove_ratsnest_for` を使うため既定は False。"""
    fn = RENDERERS.get(getattr(obj, "KIND", None))
    if fn:
        fn(scene, obj, board)
    if update_ratsnest:
        rebuild_ratsnest(scene, board)


def scene_layers(scene, *, include_aux: bool = False) -> list:
    """シーン上のレイヤ名一覧。既定では補助タグ('_'始まり: _outline/_ratsnest/_via 等)を除外。"""
    names = {it.data(_K_LAYER) for it in scene.items() if it.data(_K_LAYER)}
    if not include_aux:
        names = {n for n in names if not n.startswith("_")}
    return sorted(names)


def set_layer_visible(scene, layer: str, visible: bool) -> None:
    for it in scene.items():
        if it.data(_K_LAYER) == layer:
            it.setVisible(visible)


# ============================ DRC 赤マーカー ============================

def clear_drc_markers(scene) -> None:
    for it in list(scene.items()):
        if it.data(_K_LAYER) == "_drc":
            scene.removeItem(it)


def add_drc_markers(scene, issues) -> int:
    """DRCIssue リストから赤丸マーカーを描画。where=None の Issue は無視。"""
    clear_drc_markers(scene)
    n = 0
    red = QColor("#ff3030")
    for iss in issues:
        where = getattr(iss, "where", None)
        if where is None:
            continue
        cx, cy = where
        p = P(cx, cy)
        # 二重丸（外径=120kn, 内径=40kn）+ 中央点。基板倍率を問わず視認できる
        for dia in (1_200_000, 400_000):
            it = QGraphicsEllipseItem(p.x() - dia / 2, p.y() - dia / 2, dia, dia)
            pen = QPen(red, 60000)
            pen.setCosmetic(False)
            it.setPen(pen)
            it.setBrush(QBrush(Qt.NoBrush))
            scene.addItem(_tag(it, "_drc", "drc", kind="_drc"))
        n += 1
    return n


# ============================ クリック対象の素性 ============================

def item_entity(it):
    """シーンアイテム → 元 Board オブジェクト。pad は (component, pad) タプル。

    None が返ったら「Board に対応しない」（補助タグ・ハイライト・プレビュー等）。"""
    if it is None:
        return None
    return it.data(_K_ENTITY)


# ============================ 選択ハイライト ============================
# Protel99SE 流: Shift+左クリックで選択 → 部品を構成する pad/silk アイテム自体を
# 黄色く塗る (枠ではない)。ドラッグ中はそのアイテムを setPos で物理的にずらす
# (確定で comp.at += delta して保存・再描画)。
#
# _r_component が各アイテムに data(_K_COMPONENT) = ComponentInst を貼っているので、
# 「同じ部品に属するアイテム群」を列挙できる。

_SEL_YELLOW = QColor("#ffcc00")


def _items_of(scene, comps):
    """ComponentInst リストに属するシーンアイテム列を返す."""
    sel_ids = {id(c) for c in comps}
    out = []
    for it in scene.items():
        owner = it.data(_K_COMPONENT)
        if owner is not None and id(owner) in sel_ids:
            out.append(it)
    return out


def clear_selection_outlines(scene) -> None:
    """選択ハイライトを解除: 保存しておいた元 pen/brush/位置に戻す."""
    for it in scene.items():
        saved_pen = it.data(_K_SAVED_PEN)
        if saved_pen is not None:
            it.setPen(saved_pen)
            it.setData(_K_SAVED_PEN, None)
        saved_brush = it.data(_K_SAVED_BRUSH)
        if saved_brush is not None:
            it.setBrush(saved_brush)
            it.setData(_K_SAVED_BRUSH, None)
        saved_pos = it.data(_K_SAVED_POS)
        if saved_pos is not None:
            it.setPos(saved_pos)
            it.setData(_K_SAVED_POS, None)


def set_selection_outlines(scene, comps, *, offset_nm=(0, 0)) -> None:
    """選択中部品を構成する pad/silk アイテム自体を黄色に塗り、offset 分だけ移動.

    offset_nm: ドラッグプレビュー用のシフト量 (dx_nm, dy_nm)。Y は板座標 (Y+up)。
    呼ぶたびに一旦 clear して塗り直す (offset 更新時も同じ呼び方)."""
    # 前回の塗りをまず全部復元
    clear_selection_outlines(scene)
    if not comps:
        return
    dx = float(offset_nm[0])
    dy_scene = float(-offset_nm[1])      # 板 Y+up → シーン Y-down
    for it in _items_of(scene, comps):
        # ペン色 (線系) を黄色に
        if hasattr(it, "pen"):
            try:
                p0 = it.pen()
                it.setData(_K_SAVED_PEN, QPen(p0))
                pn = QPen(p0); pn.setColor(_SEL_YELLOW); it.setPen(pn)
            except Exception:
                pass
        # ブラシ色 (塗り系: pad/Text) を黄色に
        if hasattr(it, "brush"):
            try:
                b0 = it.brush()
                if b0.style() != Qt.NoBrush:
                    it.setData(_K_SAVED_BRUSH, QBrush(b0))
                    nb = QBrush(b0); nb.setColor(_SEL_YELLOW); it.setBrush(nb)
            except Exception:
                pass
        # 位置をオフセットだけずらす (元位置を保存して、 元位置 + offset に再設定)
        cur = it.pos()
        it.setData(_K_SAVED_POS, QPointF(cur))
        it.setPos(cur.x() + dx, cur.y() + dy_scene)


# ============================ 外形編集ハンドル ===============================
# 編集モード中の頂点ハンドル (黄丸) と辺中点 (緑 "+") を描く。
# data(0)="_edit_handle" / data(3)="_vertex" or "_edge_mid" でクリック判定用。

_VERTEX_R_NM = 250_000        # 頂点ハンドル半径 (250µm 相当)。ズームに依らず視認可能。
_EDGE_MID_R_NM = 180_000      # 辺中点 "+" の腕の長さ

def clear_outline_edit_handles(scene) -> None:
    for it in list(scene.items()):
        if it.data(_K_LAYER) == "_edit_handle":
            scene.removeItem(it)


def set_outline_edit_handles(scene, vertices, *,
                              highlight_vertex: int = -1) -> None:
    """編集中の頂点列をハンドル付きで描き直す。

    vertices: [(x,y), ...] の内部 (nm) 座標。
    highlight_vertex: 強調表示したい頂点 index (ドラッグ中の頂点など)。-1 で無し。
    描画: 頂点に黄丸、辺中点に緑 "+" (挿入用)、最終辺含めて全辺対象。"""
    clear_outline_edit_handles(scene)
    if not vertices:
        return
    yellow = QColor("#ffd000")
    yellow_hi = QColor("#ffffff")
    green = QColor("#30ff60")
    n = len(vertices)
    # 頂点ハンドル
    for i, (x, y) in enumerate(vertices):
        p = P(x, y)
        r = _VERTEX_R_NM
        col = yellow_hi if i == highlight_vertex else yellow
        it = QGraphicsEllipseItem(p.x() - r, p.y() - r, 2 * r, 2 * r)
        pen = QPen(QColor("#000000"), 0)
        pen.setCosmetic(True)
        it.setPen(pen)
        it.setBrush(QBrush(col))
        scene.addItem(_tag(it, "_edit_handle", "edit_handle", kind="_vertex"))
        it.setData(_K_RATSNEST_KEY, i)            # 頂点 index を data(1) に格納
    # 辺中点 "+"
    if n >= 2:
        for i in range(n):
            a = vertices[i]
            b = vertices[(i + 1) % n]
            cx = (a[0] + b[0]) // 2
            cy = (a[1] + b[1]) // 2
            p = P(cx, cy)
            r = _EDGE_MID_R_NM
            # "+" 形を 2 本の line で描く
            for (dx1, dy1, dx2, dy2) in ((-r, 0, r, 0), (0, -r, 0, r)):
                ln = QGraphicsLineItem(p.x() + dx1, p.y() + dy1,
                                       p.x() + dx2, p.y() + dy2)
                pen = QPen(green, 60000)
                pen.setCapStyle(Qt.RoundCap)
                ln.setPen(pen)
                scene.addItem(_tag(ln, "_edit_handle", "edit_handle",
                                    kind="_edge_mid"))
                ln.setData(_K_RATSNEST_KEY, i)    # 辺 index (始点側) を保存


def set_outline_edit_preview(scene, vertices, *, closed: bool = True,
                             cursor=None) -> None:
    """編集中の外形プレビュー (鎖線) を描く。OUTLINE 色の点線。

    引数:
      closed=True  : 多角形として閉じる (既存外形編集や Polygon 編集向け)。
      closed=False : 開いた折れ線。新規作成時に「閉じる辺が遠方まで伸びて
                     biyoyon する」現象を防ぐため。
      cursor=(x,y) : 与えられたら最後の頂点からカーソルへ 1 本だけラバー
                     バンド線を引く (Protel99SE Place>Track 風)。
    確定済み外形 (build_scene が描いたもの) と区別するため _edit_handle に乗せる."""
    if not vertices:
        return
    n = len(vertices)
    pen_kind = "_edit_edge"
    def _line(a, b, kind=pen_kind):
        ap = P(*a); bp = P(*b)
        ln = QGraphicsLineItem(ap.x(), ap.y(), bp.x(), bp.y())
        pen = QPen(OUTLINE, 0); pen.setStyle(Qt.DashLine); pen.setCosmetic(True)
        ln.setPen(pen)
        scene.addItem(_tag(ln, "_edit_handle", "edit_handle", kind=kind))
    # 確定済みの辺 (v[i] → v[i+1])。閉じるかどうかは closed フラグ.
    last_idx = n if closed else n - 1
    for i in range(max(0, last_idx)):
        _line(vertices[i], vertices[(i + 1) % n])
    # ラバーバンド (最後の頂点 → カーソル)。閉じていない時のみ.
    if not closed and cursor is not None and n >= 1:
        _line(vertices[-1], cursor, kind="_edit_rubber")
