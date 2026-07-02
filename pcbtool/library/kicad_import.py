"""library.kicad_import — KiCad .kicad_mod (S-expression) → pcbtool.Footprint.

KiCad 公式ライブラリ (https://gitlab.com/kicad/libraries/kicad-footprints,
CC-BY-SA 4.0) のフットプリントを 1 ファイル単位で取り込む。

公開 API:
  - import_kicad_mod(path) -> Footprint
  - import_kicad_dir(dir)  -> dict[name, Footprint]

依存: stdlib のみ (S-expr パーサ自作)。

レイヤマッピング:
  F.Cu     -> top                 (SMD)
  B.Cu     -> bottom              (SMD)
  *.Cu     -> multi               (THT, 全銅箔貫通)
  F.SilkS  -> top_silk
  B.SilkS  -> bottom_silk
  F.CrtYd / F.Fab / その他は無視 (pcbtool は持っていない)

座標: KiCad は mm 単位、pcbtool は nm (=1e6 倍)、原点は部品中心で両者一致。
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from ..pcb.objects import Pad, PadShape, Track, Arc
from .footprint import Footprint

__all__ = ["import_kicad_mod", "import_kicad_dir"]


# ----------------------------------------------------------------------------
# 最小 S-expression パーサ
# ----------------------------------------------------------------------------
_TOKEN_RE = re.compile(r'\s*(?:("(?:[^"\\]|\\.)*")|([()])|([^\s()]+))')


def _tokenize(text: str):
    pos = 0
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m:
            break
        pos = m.end()
        quoted, paren, atom = m.groups()
        if quoted is not None:
            # `bytes(..., "utf-8").decode("unicode_escape")` は UTF-8
            # マルチバイトを Latin-1 として解釈してしまい、非 ASCII (例: "抵抗")
            # が mojibake になる。KiCad が実際にエスケープする文字は \\ と \"
            # のみなので、その 2 種だけを単純置換する (一時マーカー経由で順序
            # 依存を回避)。
            raw = quoted[1:-1]
            unesc = raw.replace("\\\\", "\x00").replace("\\\"", "\"").replace("\x00", "\\")
            yield ("STR", unesc)
        elif paren:
            yield (paren, paren)
        elif atom:
            yield ("ATOM", atom)


def _parse(tokens) -> list:
    """tokens iterator から 1 つの S 式を読む。"""
    tok = next(tokens)
    kind, val = tok
    if kind == "(":
        items = []
        while True:
            try:
                nxt = next(tokens)
            except StopIteration:
                raise ValueError("unmatched (")
            if nxt[0] == ")":
                return items
            # 戻すためのワークアラウンド: chain した generator
            items.append(_parse(_chain([nxt], tokens)))
    if kind == ")":
        raise ValueError("unexpected )")
    if kind == "STR":
        return val
    # ATOM: 数値ならパース
    try:
        if "." in val or "e" in val.lower():
            return float(val)
        return int(val)
    except ValueError:
        return val             # シンボル文字列


def _chain(prefix, it):
    for x in prefix:
        yield x
    for x in it:
        yield x


def parse_sexpr(text: str):
    return _parse(_tokenize(text))


# ----------------------------------------------------------------------------
# Footprint 抽出
# ----------------------------------------------------------------------------
def _mm_to_nm(v) -> int:
    return int(round(float(v) * 1_000_000))


def _find(node, key: str):
    """node (list) の直下から (key ...) を 1 つ返す (なければ None)."""
    for it in node:
        if isinstance(it, list) and it and it[0] == key:
            return it
    return None


def _find_all(node, key: str):
    return [it for it in node if isinstance(it, list) and it and it[0] == key]


_PAD_SHAPE_MAP = {
    "circle":    PadShape.ROUND,
    "oval":      PadShape.ROUND,
    "rect":      PadShape.RECT,
    "roundrect": PadShape.RECT,        # 近似 (pcbtool の Gerber は四隅丸めず)
    "trapezoid": PadShape.RECT,
    "custom":    PadShape.RECT,
}


def _layers_to_pcbtool(layer_strs: list, pad_type: str) -> tuple:
    """KiCad の (layers ...) リストから pcbtool の (layer, plated) を返す."""
    layers = set(layer_strs)
    if pad_type in ("thru_hole", "np_thru_hole"):
        plated = pad_type == "thru_hole"
        return ("multi", plated)
    # SMD: F.Cu / B.Cu 排他
    if "F.Cu" in layers:
        return ("top", True)
    if "B.Cu" in layers:
        return ("bottom", True)
    if "*.Cu" in layers:
        return ("multi", True)
    return ("top", True)               # フォールバック


_SILK_LAYER_MAP = {
    "F.SilkS": "top_silk",
    "B.SilkS": "bottom_silk",
}


def _extract_pad(node) -> Pad | None:
    """(pad "num" type shape (at x y [rot]) (size w h) [(drill ...)] (layers ...))"""
    if len(node) < 4:
        return None
    name = str(node[1])
    pad_type = str(node[2])
    shape_str = str(node[3])
    at = _find(node, "at")
    size = _find(node, "size")
    drill = _find(node, "drill")
    layers_node = _find(node, "layers")
    if at is None or size is None or layers_node is None:
        return None

    x = _mm_to_nm(at[1]); y = _mm_to_nm(at[2])
    # KiCad の回転角は小数 (45.5 など) があり得るので int() で truncate
    # するとパッド向きがずれる。float で受けて最後に四捨五入する。
    rotation = float(at[3]) if len(at) > 3 else 0.0
    # KiCad は Y 軸下向き; pcbtool は Y 軸上向きなので Y 反転.
    # 同時に「回転角」も反転 (CW/CCW 整合のため). 反転漏れで
    # KiCad と pcbtool で部品が逆向きに置かれていた.
    y = -y
    rotation = int(round((-rotation) % 360))

    w = _mm_to_nm(size[1]); h = _mm_to_nm(size[2])
    hole = 0
    if drill is not None:
        # (drill d) または (drill oval w h)
        if drill[1] == "oval" and len(drill) >= 4:
            hole = _mm_to_nm(max(drill[2], drill[3]))
        else:
            hole = _mm_to_nm(drill[1])

    layer_strs = [str(s) for s in layers_node[1:]]
    layer, plated = _layers_to_pcbtool(layer_strs, pad_type)
    shape = _PAD_SHAPE_MAP.get(shape_str, PadShape.RECT)

    return Pad(name=name, at=(x, y), size=(w, h), hole=hole, shape=shape,
                layer=layer, rotation=rotation, plated=plated)


def _stroke_width(node) -> int:
    """(stroke (width w) ...) を nm で。なければ既定 0.1mm。"""
    s = _find(node, "stroke")
    if s is None:
        return _mm_to_nm(0.1)
    w = _find(s, "width")
    return _mm_to_nm(w[1]) if w else _mm_to_nm(0.1)


def _silk_layer(node) -> str | None:
    lay = _find(node, "layer")
    if lay is None:
        return None
    return _SILK_LAYER_MAP.get(str(lay[1]))


def _xy(node) -> tuple:
    """KiCad (start x y) / (end x y) など → (x_nm, -y_nm)。Y 軸反転。"""
    return (_mm_to_nm(node[1]), -_mm_to_nm(node[2]))


def _extract_fp_line(node) -> list:
    layer = _silk_layer(node)
    if layer is None:
        return []
    start = _find(node, "start"); end = _find(node, "end")
    if start is None or end is None:
        return []
    return [Track(start=_xy(start), end=_xy(end), width=_stroke_width(node),
                   layer=layer)]


def _extract_fp_rect(node) -> list:
    layer = _silk_layer(node)
    if layer is None:
        return []
    s = _find(node, "start"); e = _find(node, "end")
    if s is None or e is None:
        return []
    x1, y1 = _xy(s); x2, y2 = _xy(e)
    w = _stroke_width(node)
    return [
        Track(start=(x1, y1), end=(x2, y1), width=w, layer=layer),
        Track(start=(x2, y1), end=(x2, y2), width=w, layer=layer),
        Track(start=(x2, y2), end=(x1, y2), width=w, layer=layer),
        Track(start=(x1, y2), end=(x1, y1), width=w, layer=layer),
    ]


def _extract_fp_circle(node) -> list:
    """(fp_circle (center x y) (end x y) ...) → 360 度の Arc 近似."""
    layer = _silk_layer(node)
    if layer is None:
        return []
    c = _find(node, "center"); e = _find(node, "end")
    if c is None or e is None:
        return []
    cx, cy = _xy(c); ex, ey = _xy(e)
    r = int(round(math.hypot(ex - cx, ey - cy)))
    return [Arc(center=(cx, cy), radius=r,
                 start_angle=0, end_angle=360,
                 width=_stroke_width(node), layer=layer)]


def _extract_fp_arc(node) -> list:
    """(fp_arc (start x y) (mid x y) (end x y) ...).

    pcbtool Arc は (center, radius, start_angle_deg, end_angle_deg) 形式。
    KiCad の start/mid/end から、円の中心・半径・端点角度を計算する。
    """
    layer = _silk_layer(node)
    if layer is None:
        return []
    s = _find(node, "start"); m = _find(node, "mid"); e = _find(node, "end")
    if s is None or e is None:
        return []
    if m is None:
        # mid 無しは旧形式 (start から end の弧角度を別フィールドで指定)。pass。
        return []
    sx, sy = _xy(s); mx, my = _xy(m); ex, ey = _xy(e)
    # 3 点を通る円の中心: 行列式
    d = 2 * (sx * (my - ey) + mx * (ey - sy) + ex * (sy - my))
    if d == 0:
        return []
    cx = ((sx * sx + sy * sy) * (my - ey)
          + (mx * mx + my * my) * (ey - sy)
          + (ex * ex + ey * ey) * (sy - my)) / d
    cy = ((sx * sx + sy * sy) * (ex - mx)
          + (mx * mx + my * my) * (sx - ex)
          + (ex * ex + ey * ey) * (mx - sx)) / d
    r = math.hypot(sx - cx, sy - cy)
    sa = math.degrees(math.atan2(sy - cy, sx - cx))
    ea = math.degrees(math.atan2(ey - cy, ex - cx))
    # 角度方向: mid_angle を参考に sweep を決める
    return [Arc(center=(int(round(cx)), int(round(cy))), radius=int(round(r)),
                 start_angle=int(round(sa)), end_angle=int(round(ea)),
                 width=_stroke_width(node), layer=layer)]


def _extract_silk(root) -> list:
    """fp_line / fp_rect / fp_circle / fp_arc から silk オブジェクト列を返す."""
    out = []
    for it in root:
        if not isinstance(it, list) or not it:
            continue
        head = it[0]
        if head == "fp_line":
            out.extend(_extract_fp_line(it))
        elif head == "fp_rect":
            out.extend(_extract_fp_rect(it))
        elif head == "fp_circle":
            out.extend(_extract_fp_circle(it))
        elif head == "fp_arc":
            out.extend(_extract_fp_arc(it))
        # fp_text は省略 (REF/VAL は pcbtool 側の placeholder 置換に任せる)
    return out


def import_kicad_mod(path) -> Footprint:
    """1 つの .kicad_mod を読み込んで Footprint を返す."""
    text = Path(path).read_text(encoding="utf-8")
    root = parse_sexpr(text)
    # 空 S 式 `()` や壊れた入力で root == [] のとき root[0] は
    # IndexError になる。長さチェックを先に入れて ValueError に正規化する。
    if not isinstance(root, list) or not root or root[0] != "footprint":
        raise ValueError(f"not a kicad footprint: {path}")
    name = str(root[1])
    desc_node = _find(root, "descr")
    description = str(desc_node[1]) if desc_node else ""

    pads = []
    for pad_node in _find_all(root, "pad"):
        p = _extract_pad(pad_node)
        if p is not None:
            pads.append(p)

    silk = _extract_silk(root)
    return Footprint(name=name, description=description, pads=pads, silk=silk)


def import_kicad_dir(dir_path) -> dict:
    """ディレクトリ内の全 *.kicad_mod を取り込む。

    KiCad の "*.pretty/" ディレクトリ規約と通常ディレクトリ両方に対応。
    """
    base = Path(dir_path)
    out: dict = {}
    for p in base.rglob("*.kicad_mod"):
        try:
            fp = import_kicad_mod(p)
            out[fp.name] = fp
        except Exception as e:                    # noqa: BLE001
            print(f"  skip {p.name}: {e}")
    return out
