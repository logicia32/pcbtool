"""schematic.objects — 回路図のオブジェクト定義（registry 自己登録）.

公開API: OBJECTS, PinType, PortType, Pin, Component, Wire, Bus,
         NetLabel, PowerPort, Port, Junction
依存:     core (Entity/geometry/registry)
不変条件: 永続オブジェクトは Entity 継承 + KIND を持ち、OBJECTS に登録される。
          新プリミティブ追加 = このファイルにクラスを足し @OBJECTS.register するだけ
          （Schematic コンテナと io は変更不要）。座標は内部単位(nm)の整数。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..core import Entity, Registry, Point, pt, rotate, transform, decode_point

__all__ = [
    "OBJECTS", "PinType", "PortType", "Pin", "Component", "Wire", "Bus",
    "NetLabel", "PowerPort", "Port", "Junction", "SheetSymbol",
]

OBJECTS = Registry("schematic.objects")


class PinType(str, Enum):
    INPUT = "input"; OUTPUT = "output"; IO = "io"; POWER = "power"
    PASSIVE = "passive"; OPEN_COLLECTOR = "open_collector"
    OPEN_EMITTER = "open_emitter"; HIZ = "hiz"; NC = "nc"


class PortType(str, Enum):
    INPUT = "input"; OUTPUT = "output"; BIDIR = "bidir"; POWER = "power"


# ---- ネスト要素（top-level ではないので OBJECTS 非登録） --------------------

@dataclass
class Pin(Entity):
    KIND = "pin"
    number: str = ""
    name: str = ""
    type: PinType = PinType.PASSIVE
    at: Point = (0, 0)          # 部品ローカル座標（ピンの根元）
    length: int = 2_540_000     # 既定 100mil。ピンが伸びる長さ
    rotation: int = 0           # 0/90/180/270。ピンが出る向き

    def __post_init__(self):
        self.at = pt(*self.at)
        if isinstance(self.type, str):
            self.type = PinType(self.type)

    def endpoint(self) -> Point:
        """接続端（配線が繋がる側）の部品ローカル座標。"""
        ex, ey = rotate((self.length, 0), self.rotation)
        return (self.at[0] + ex, self.at[1] + ey)

    @classmethod
    def from_dict(cls, d: dict) -> "Pin":
        return cls(number=d["number"], name=d.get("name", ""),
                   type=d.get("type", "passive"), at=decode_point(d.get("at", (0, 0))),
                   length=d.get("length", 2_540_000), rotation=d.get("rotation", 0))


# ---- top-level オブジェクト ------------------------------------------------

@OBJECTS.register("component")
@dataclass
class Component(Entity):
    KIND = "component"
    GEOM_POINTS = ("at",)
    designator: str = "?"
    libref: str = ""
    comment: str = ""
    footprint: str = ""
    at: Point = (0, 0)
    rotation: int = 0
    mirror: bool = False
    pins: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)

    def __post_init__(self):
        self.at = pt(*self.at)

    def pin_world(self, pin: Pin) -> Point:
        return transform(pin.endpoint(), self.at, self.rotation, self.mirror)

    @classmethod
    def from_dict(cls, d: dict) -> "Component":
        return cls(
            designator=d["designator"], libref=d.get("libref", ""),
            comment=d.get("comment", ""), footprint=d.get("footprint", ""),
            at=decode_point(d.get("at", (0, 0))), rotation=d.get("rotation", 0),
            mirror=d.get("mirror", False),
            pins=[Pin.from_dict(p) for p in d.get("pins", [])],
            fields=dict(d.get("fields", {})),
        )


@OBJECTS.register("wire")
@dataclass
class Wire(Entity):
    KIND = "wire"
    GEOM_POINT_LISTS = ("points",)
    points: list = field(default_factory=list)

    def __post_init__(self):
        self.points = [pt(*p) for p in self.points]

    @classmethod
    def from_dict(cls, d: dict) -> "Wire":
        return cls(points=[decode_point(p) for p in d.get("points", [])])


@OBJECTS.register("bus")
@dataclass
class Bus(Entity):
    KIND = "bus"
    GEOM_POINT_LISTS = ("points",)
    name: str = ""
    points: list = field(default_factory=list)

    def __post_init__(self):
        self.points = [pt(*p) for p in self.points]

    @classmethod
    def from_dict(cls, d: dict) -> "Bus":
        return cls(name=d.get("name", ""),
                   points=[decode_point(p) for p in d.get("points", [])])


@OBJECTS.register("net_label")
@dataclass
class NetLabel(Entity):
    KIND = "net_label"
    GEOM_POINTS = ("at",)
    text: str = ""
    at: Point = (0, 0)

    def __post_init__(self):
        self.at = pt(*self.at)

    @classmethod
    def from_dict(cls, d: dict) -> "NetLabel":
        return cls(text=d["text"], at=decode_point(d.get("at", (0, 0))))


@OBJECTS.register("power_port")
@dataclass
class PowerPort(Entity):
    """電源/GND シンボル。`net` が与えるネット名（VCC/GND 等）。"""
    KIND = "power_port"
    GEOM_POINTS = ("at",)
    net: str = ""
    style: str = "bar"          # bar/gnd/circle など（描画ヒント）
    at: Point = (0, 0)

    def __post_init__(self):
        self.at = pt(*self.at)

    @classmethod
    def from_dict(cls, d: dict) -> "PowerPort":
        return cls(net=d["net"], style=d.get("style", "bar"),
                   at=decode_point(d.get("at", (0, 0))))


@OBJECTS.register("port")
@dataclass
class Port(Entity):
    """シート間ポート。"""
    KIND = "port"
    GEOM_POINTS = ("at",)
    name: str = ""
    type: PortType = PortType.BIDIR
    at: Point = (0, 0)

    def __post_init__(self):
        self.at = pt(*self.at)
        if isinstance(self.type, str):
            self.type = PortType(self.type)

    @classmethod
    def from_dict(cls, d: dict) -> "Port":
        return cls(name=d["name"], type=d.get("type", "bidir"),
                   at=decode_point(d.get("at", (0, 0))))


@OBJECTS.register("junction")
@dataclass
class Junction(Entity):
    """配線の接続点（交差を電気的に接続する）。"""
    KIND = "junction"
    GEOM_POINTS = ("at",)
    at: Point = (0, 0)

    def __post_init__(self):
        self.at = pt(*self.at)

    @classmethod
    def from_dict(cls, d: dict) -> "Junction":
        return cls(at=decode_point(d.get("at", (0, 0))))


_ENTRY_PITCH = 2_540_000          # 100mil


@OBJECTS.register("sheet_symbol")
@dataclass
class SheetSymbol(Entity):
    """階層シート参照ブロック。子シート(別ファイル)を表し、entries(ポート)で接続する。"""
    KIND = "sheet_symbol"
    GEOM_POINTS = ("at",)
    name: str = "Sheet"
    sheet: str = ""                          # 子シートのファイル名
    at: Point = (0, 0)                       # 左上隅
    size: Point = (5_080_000, 5_080_000)     # 既定 200x200mil
    entries: list = field(default_factory=list)  # [{name, side('left'|'right')}]

    def __post_init__(self):
        self.at = pt(*self.at); self.size = pt(*self.size)

    def entry_point(self, idx: int) -> Point:
        """entries[idx] の接続点（ワールド nm）。左右の辺に上から並べる。"""
        e = self.entries[idx]
        side = e.get("side", "left")
        left = [i for i, x in enumerate(self.entries) if x.get("side", "left") == "left"]
        right = [i for i, x in enumerate(self.entries) if x.get("side", "left") == "right"]
        seq = left if side == "left" else right
        row = seq.index(idx)
        y = self.at[1] - _ENTRY_PITCH * (row + 1)
        x = self.at[0] if side == "left" else self.at[0] + self.size[0]
        return (x, y)

    @classmethod
    def from_dict(cls, d: dict) -> "SheetSymbol":
        return cls(name=d.get("name", "Sheet"), sheet=d.get("sheet", ""),
                   at=decode_point(d.get("at", (0, 0))),
                   size=decode_point(d.get("size", (5_080_000, 5_080_000))),
                   entries=[dict(e) for e in d.get("entries", [])])
