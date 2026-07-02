"""pcb.objects — 基板のプリミティブ定義（registry 自己登録）.

公開API: PCB_OBJECTS, PadShape, Pad, Track, Via, Arc, Fill, Polygon,
         Text, ComponentInst
依存:     core (Entity/geometry/registry)
不変条件: 永続オブジェクトは Entity 継承 + KIND を持ち PCB_OBJECTS に登録される。
          新プリミティブ追加 = ここにクラスを足し @PCB_OBJECTS.register するだけ
          （Board 容器と io は変更不要）。座標・寸法は内部単位(nm)の整数。
          レイヤは name 文字列で参照、ネットは name 文字列で参照。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..core import Entity, Registry, Point, pt, transform, decode_point

__all__ = [
    "PCB_OBJECTS", "PadShape", "Pad", "Track", "Via", "Arc", "Fill",
    "Polygon", "Text", "ComponentInst",
]

PCB_OBJECTS = Registry("pcb.objects")


class PadShape(str, Enum):
    ROUND = "round"
    RECT = "rect"
    OCT = "oct"


@dataclass
class Pad(Entity):
    KIND = "pad"
    GEOM_POINTS = ("at",)
    name: str = ""              # パッド番号/名（例 "1", "A2"）
    at: Point = (0, 0)
    size: Point = (0, 0)        # (width, height)
    shape: PadShape = PadShape.ROUND
    hole: int = 0               # 0 なら SMD、>0 なら THT
    layer: str = "multi"        # THT は "multi"、SMD は "top"/"bottom"
    rotation: int = 0
    net: str = ""
    plated: bool = True         # False = NPTH (機構穴/DSUB 固定穴等)。drill 出力で分離

    def __post_init__(self):
        self.at = pt(*self.at); self.size = pt(*self.size)
        if isinstance(self.shape, str):
            self.shape = PadShape(self.shape)

    @property
    def is_smd(self) -> bool:
        return self.hole == 0

    @classmethod
    def from_dict(cls, d: dict) -> "Pad":
        return cls(name=d.get("name", ""), at=decode_point(d.get("at", (0, 0))),
                   size=decode_point(d.get("size", (0, 0))),
                   shape=d.get("shape", "round"), hole=d.get("hole", 0),
                   layer=d.get("layer", "multi"), rotation=d.get("rotation", 0),
                   net=d.get("net", ""), plated=d.get("plated", True))


@dataclass
class Track(Entity):
    KIND = "track"
    GEOM_POINTS = ("start", "end")
    start: Point = (0, 0)
    end: Point = (0, 0)
    width: int = 0
    layer: str = "top"
    net: str = ""

    def __post_init__(self):
        self.start = pt(*self.start); self.end = pt(*self.end)

    @classmethod
    def from_dict(cls, d: dict) -> "Track":
        return cls(start=decode_point(d["start"]), end=decode_point(d["end"]),
                   width=d.get("width", 0), layer=d.get("layer", "top"),
                   net=d.get("net", ""))


@dataclass
class Via(Entity):
    KIND = "via"
    GEOM_POINTS = ("at",)
    at: Point = (0, 0)
    diameter: int = 0
    hole: int = 0
    from_layer: str = "top"
    to_layer: str = "bottom"
    net: str = ""

    def __post_init__(self):
        self.at = pt(*self.at)

    @classmethod
    def from_dict(cls, d: dict) -> "Via":
        return cls(at=decode_point(d["at"]), diameter=d.get("diameter", 0),
                   hole=d.get("hole", 0), from_layer=d.get("from_layer", "top"),
                   to_layer=d.get("to_layer", "bottom"), net=d.get("net", ""))


@dataclass
class Arc(Entity):
    KIND = "arc"
    GEOM_POINTS = ("center",)
    center: Point = (0, 0)
    radius: int = 0
    start_angle: float = 0.0
    end_angle: float = 360.0
    width: int = 0
    layer: str = "top_silk"

    def __post_init__(self):
        self.center = pt(*self.center)

    @classmethod
    def from_dict(cls, d: dict) -> "Arc":
        return cls(center=decode_point(d["center"]), radius=d.get("radius", 0),
                   start_angle=d.get("start_angle", 0.0),
                   end_angle=d.get("end_angle", 360.0), width=d.get("width", 0),
                   layer=d.get("layer", "top_silk"))


@dataclass
class Fill(Entity):
    KIND = "fill"
    GEOM_POINTS = ("p1", "p2")
    p1: Point = (0, 0)
    p2: Point = (0, 0)
    layer: str = "top"
    net: str = ""

    def __post_init__(self):
        self.p1 = pt(*self.p1); self.p2 = pt(*self.p2)

    @classmethod
    def from_dict(cls, d: dict) -> "Fill":
        return cls(p1=decode_point(d["p1"]), p2=decode_point(d["p2"]),
                   layer=d.get("layer", "top"), net=d.get("net", ""))


@dataclass
class Polygon(Entity):
    """ポリゴンプレーン（ベタ GND 等）。

    holes:  内側に「抜き」を持つ場合の内輪の集合。各 hole は閉じた頂点列。
            Gerber では LPC (clear polarity) 領域として出力される。
            アンチパッド (他ネット銅箔の周囲をクリアランス分抜く) で使う。
    closed: True で閉じた多角形 (面 = ベタ / Keep-out ゾーン)。False で開いた
            折れ線 (Mechanical/Outline 上の線描き用)。DRC/autoroute は閉じた
            ものだけを領域として扱い、開いたものは描画装飾扱い."""
    KIND = "polygon"
    GEOM_POINT_LISTS = ("outline",)        # 移動/回転は外輪のみで OK
    outline: list = field(default_factory=list)
    layer: str = "top"
    net: str = ""
    holes: list = field(default_factory=list)    # list[list[Point]]
    closed: bool = True

    def __post_init__(self):
        self.outline = [pt(*p) for p in self.outline]
        self.holes = [[pt(*p) for p in ring] for ring in self.holes]

    def translate(self, dx: int, dy: int) -> None:
        # holes は list[list[Point]] で GEOM_POINT_LISTS には載らないので明示変換
        super().translate(dx, dy)
        self.holes = [[(x + dx, y + dy) for x, y in ring] for ring in self.holes]

    def rotate(self, deg: int, center=(0, 0)) -> None:
        from ..core import rotate as _rot
        super().rotate(deg, center)
        cx, cy = center

        def r(p):
            rx, ry = _rot((p[0] - cx, p[1] - cy), deg)
            return (rx + cx, ry + cy)
        self.holes = [[r(p) for p in ring] for ring in self.holes]

    @classmethod
    def from_dict(cls, d: dict) -> "Polygon":
        return cls(outline=[decode_point(p) for p in d.get("outline", [])],
                   layer=d.get("layer", "top"), net=d.get("net", ""),
                   holes=[[decode_point(p) for p in ring]
                          for ring in d.get("holes", [])],
                   closed=bool(d.get("closed", True)))


@dataclass
class Text(Entity):
    KIND = "text"
    GEOM_POINTS = ("at",)
    text: str = ""
    at: Point = (0, 0)
    height: int = 0
    layer: str = "top_silk"
    rotation: int = 0

    def __post_init__(self):
        self.at = pt(*self.at)

    @classmethod
    def from_dict(cls, d: dict) -> "Text":
        return cls(text=d.get("text", ""), at=decode_point(d.get("at", (0, 0))),
                   height=d.get("height", 0), layer=d.get("layer", "top_silk"),
                   rotation=d.get("rotation", 0))


@dataclass
class ComponentInst(Entity):
    """配置されたフットプリント実体（パッド群＋シルクを内包）。

    silk は部品ローカル座標のプリミティブ列 (Track/Arc/Text/...) で、scene 側で
    部品の at/rotation/side を適用して描画する。Text の `{REF}` / `{VAL}` は
    描画時に designator / value で置換される。
    value は型番や定数表示用 (例 "PIC16F84" / "10k") で designator とは別物。"""
    KIND = "component"
    GEOM_POINTS = ("at",)
    designator: str = "?"
    footprint: str = ""
    at: Point = (0, 0)
    rotation: int = 0
    side: str = "top"           # top / bottom
    pads: list = field(default_factory=list)
    silk: list = field(default_factory=list)     # ローカル座標の Track/Arc/Text 等
    value: str = ""             # 型番・値 (REF とは別。シルクの {VAL} に展開)

    def __post_init__(self):
        self.at = pt(*self.at)

    def pad_world(self, pad: Pad) -> Point:
        return transform(pad.at, self.at, self.rotation, self.side == "bottom")

    @classmethod
    def from_dict(cls, d: dict) -> "ComponentInst":
        from .. import pcb as _pcb       # 循環回避: 名前空間経由でレジストリ取得
        silk_objs = []
        for sd in d.get("silk", []):
            klass = _pcb.PCB_OBJECTS.get(sd.get("kind", ""))
            if klass:
                silk_objs.append(klass.from_dict(sd))
        return cls(designator=d["designator"], footprint=d.get("footprint", ""),
                   at=decode_point(d.get("at", (0, 0))), rotation=d.get("rotation", 0),
                   side=d.get("side", "top"),
                   pads=[Pad.from_dict(p) for p in d.get("pads", [])],
                   silk=silk_objs,
                   value=d.get("value", ""))


for _c in (Pad, Track, Via, Arc, Fill, Polygon, Text, ComponentInst):
    PCB_OBJECTS.register(_c.KIND, _c)
