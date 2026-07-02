"""pcb.pour — 銅箔ベタ (ground pour) を生成して Board に追加.

公開API: gnd_pour
依存:     core, pcb.board, pcb.objects, pcb.rules
不変条件: ベタは Polygon (outline + holes) として表現する。holes は他ネット銅箔の
          周囲を clearance 分インフレートした軸並行矩形で抜く。SMD/THT パッド、
          Track (角度問わず bbox 近似)、Via、機構穴 (NPTH) を抜き対象とする。
          ベタネット (既定 "GND") に属する銅箔は抜かない (=導通)。
          層は 2 層基板の裏面 (既定 "bottom") を想定するが top にも置ける。
          同層・同ネットの既存 Polygon は冪等性のため新規追加前に除去する。
"""
from __future__ import annotations

from ..core import to_internal as _ti
from .board import Board
from .objects import Polygon
from .rules import RuleKind

__all__ = ["gnd_pour"]


def _pad_world_bbox(inst, pad) -> tuple[int, int, int, int]:
    """パッドのワールド bbox (xmin, ymin, xmax, ymax). 90/270 回転で寸法入替."""
    cx, cy = inst.pad_world(pad)
    eff_rot = (inst.rotation + pad.rotation) % 360
    w, h = pad.size
    if eff_rot in (90, 270):
        w, h = h, w
    hx, hy = w // 2, h // 2
    return (cx - hx, cy - hy, cx + hx, cy + hy)


def _eff_pad_layer(inst, pad) -> str:
    if pad.layer == "multi":
        return "multi"
    if inst.side == "bottom":
        return {"top": "bottom", "bottom": "top"}.get(pad.layer, pad.layer)
    return pad.layer


def _track_bbox(t) -> tuple[int, int, int, int]:
    xs = (t.start[0], t.end[0]); ys = (t.start[1], t.end[1])
    hw = t.width // 2
    return (min(xs) - hw, min(ys) - hw, max(xs) + hw, max(ys) + hw)


def _via_bbox(v) -> tuple[int, int, int, int]:
    r = v.diameter // 2
    return (v.at[0] - r, v.at[1] - r, v.at[0] + r, v.at[1] + r)


def _inflate_to_ring(box: tuple[int, int, int, int], pad: int) -> list:
    x1, y1, x2, y2 = box
    x1 -= pad; y1 -= pad; x2 += pad; y2 += pad
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def gnd_pour(board: Board, *, layer: str = "bottom", net: str = "GND",
             clearance: int | None = None, outline: list | None = None) -> Polygon:
    """指定層に net 銅箔ベタを敷く。生成した Polygon を board に追加して返す。

    clearance=None なら board ルール (RuleKind.CLEARANCE for net) を使う (フォールバック 10mil)。
    outline=None なら board.outline を使う (なければエラー)。

    同層・同ネットの既存 Polygon は除去してから追加する (冪等)。
    """
    if clearance is None:
        r = board.rule(RuleKind.CLEARANCE, net=net)
        clearance = (r.min if r else 0) or _ti(10, "mil")
    if clearance < 0:
        from ..core import ValidationError
        raise ValidationError(f"gnd_pour: clearance は非負: {clearance}")

    if outline is None:
        if not board.outline or len(board.outline) < 3:
            from ..core import ValidationError
            raise ValidationError("gnd_pour: board.outline が未設定 (3 点以上必要)")
        outline = list(board.outline)
        # 閉ループ最終点は重複させない (G36 自動クローズに任せる)
        if outline[0] == outline[-1] and len(outline) > 3:
            outline = outline[:-1]
    else:
        # outline=[] や 2 点以下を渡されたとき、Polygon は作られるが
        # Gerber 側で `len(outline) < 3` により出力されず、しかも既存同層同ネット
        # pour は除去済みのため「黙って消える」不整合になる。明示 fail させる。
        if len(outline) < 3:
            from ..core import ValidationError
            raise ValidationError("gnd_pour: outline は 3 点以上必要")

    # 抜き対象を集める。pour 自身 (同 net) に属する銅箔は抜かない。
    holes: list = []

    # パッド
    for inst in board.components:
        for pad in inst.pads:
            el = _eff_pad_layer(inst, pad)
            on_layer = (el == "multi") or (el == layer)
            if not on_layer:
                continue
            # NPTH (機構穴) はネットを問わず必ず抜く: 非メッキでベタに接続できない
            # その他はベタネットと同じなら抜かない (=導通)
            if pad.net == net and pad.plated:
                continue
            holes.append(_inflate_to_ring(_pad_world_bbox(inst, pad), clearance))

    # トラック (現層のみ、他ネット)
    for t in board.of_kind("track"):
        if t.layer != layer or t.net == net or t.width <= 0:
            continue
        holes.append(_inflate_to_ring(_track_bbox(t), clearance))

    # ビア (multi 層想定: 全銅箔層に貫通する)
    for v in board.of_kind("via"):
        if v.net == net or v.diameter <= 0:
            continue
        holes.append(_inflate_to_ring(_via_bbox(v), clearance))

    # 他ネット Polygon (= 他電源 plane) を同層に既に置いている場合の抜き処理.
    # Why: 多電源 (VCC3V3 + VCC1V2 など) を同層で plane 化したい場合、後発の
    #   pour が先発 plane を bbox で抜けば物理短絡を防げる。bbox 近似でも
    #   plane 間に最低 clearance を入れる役割は十分果たす。pad/track と同じ
    #   扱い (closed=True の polygon のみ; 開いた装飾線は無視)。
    for p in board.of_kind("polygon"):
        if p.layer != layer or p.net == net:
            continue
        if not getattr(p, "closed", True) or len(p.outline) < 3:
            continue
        xs = [pt[0] for pt in p.outline]; ys = [pt[1] for pt in p.outline]
        holes.append(_inflate_to_ring(
            (min(xs), min(ys), max(xs), max(ys)), clearance))

    # 冪等: 既存の同層・同ネット pour を除去。
    # ただし closed=False の開いた線 (Mechanical / 装飾) は除去対象外
    # (同層同ネットの線まで消えてしまうため).
    board.objects = [
        o for o in board.objects
        if not (isinstance(o, Polygon) and o.layer == layer
                and o.net == net and getattr(o, "closed", True))
    ]

    poly = Polygon(outline=outline, layer=layer, net=net, holes=holes)
    board.add(poly)
    return poly
