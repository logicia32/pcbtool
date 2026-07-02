"""pcbtool.chips — チップモデル（論理ピン名 ↔ パッド番号）と標準チップライブラリ.

公開API: ChipModel, PinGroup, <チップ定数群>
依存:     なし (純データ + 型のみ)
不変条件: ChipModel は frozen dataclass。pins の値は str (単一パッド) または
          list[str] (複数パッド: GND が pin 7/18/21 など)。論理ピン名は
          データシートの呼び名 ("VCC", "GND", "TXD", "USBDP" 等) を優先。

使い方:
    from pcbtool.chips import FT232RL
    u1 = c.add_chip("U1", FT232RL, at_mm=(38, 28))
    c.net("VBUS", u1.VCC, u1.VCCIO, c1[1])      # 単一ピン
    c.net("GND",  u1.GND, u1.AGND, u1.TEST)     # u1.GND は 3 パッド → 自動展開

なぜ:
    数値ピンを覚えるコストを排除し、データシートの呼び名のまま設計を書けるように
    する。これによって AI が再利用可能な回路を書けるようになり、設計の可読性も
    上がる ("FT232RL の VCC は pin 20" を毎回データシート参照しなくて済む)。
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "ChipModel", "PinGroup",
    # チップ定数
    "FT232RL", "LM324", "NE555", "ATTINY85", "ATMEGA328P",
    "PIC16F84A", "HC74_595",
]


class PinGroup(list):
    """1 つの論理ピンが複数パッドに対応する場合の戻り型 (GND 等).

    list[PinHandle] のサブクラス。Circuit.net() はこれを受け取ったら
    含まれる全 PinHandle を順次ネットに追加する。
    """
    def __repr__(self) -> str:
        return f"<PinGroup [{', '.join(repr(p) for p in self)}]>"


@dataclass(frozen=True)
class ChipModel:
    """チップ部品の論理モデル.

    name        : 型番 (例 "FT232RL")
    footprint   : 物理 footprint 名 (library に登録済み。例 "SSOP-28")
    pins        : 論理名 → パッド名 (str) または パッド名リスト (list[str])
                  ex: {"VCC": "20", "GND": ["7", "18", "21"], "TXD": "1"}
    description : 補足説明 (人/AI 双方向け)
    """
    name: str
    footprint: str
    pins: dict = field(default_factory=dict)
    description: str = ""

    def __post_init__(self):
        # 検証 + 正規化: int は str 化、list[int] は list[str] 化 (frozen のため
        # object.__setattr__ で書き換える)。
        norm: dict = {}
        for k, v in self.pins.items():
            if isinstance(v, str):
                norm[k] = v
            elif isinstance(v, int):
                norm[k] = str(v)
            elif isinstance(v, (list, tuple)) and all(
                    isinstance(x, (str, int)) for x in v):
                norm[k] = [str(x) for x in v]
            else:
                raise TypeError(
                    f"ChipModel {self.name}: pin {k!r} の値は str/int/list: "
                    f"受領 {v!r}")
        object.__setattr__(self, "pins", norm)

    def pad_names(self, logical: str) -> list:
        """論理ピン名 → 全パッド名リスト (常に list, 単一でも 1 要素)."""
        v = self.pins[logical]
        return v if isinstance(v, list) else [v]

    def has(self, logical: str) -> bool:
        return logical in self.pins

    def logical_names(self) -> list:
        return list(self.pins.keys())


# ============================================================================
# 標準チップ定義 (データシートと既存デモから検証済み)
# ============================================================================

# FTDI USB-UART bridge. 既存 examples/ftdi_dsub.py のピン記述と一致.
FT232RL = ChipModel(
    name="FT232RL",
    footprint="SSOP-28",
    description="FTDI USB to UART bridge IC, 3.3V/5V VCCIO, 1Mbaud max.",
    pins={
        "TXD": 1, "DTR": 2, "RTS": 3, "VCCIO": 4, "RXD": 5,
        "RI": 6, "GND": [7, 18, 21], "DSR": 9, "DCD": 10,
        "CTS": 11, "CBUS4": 12, "CBUS2": 13, "CBUS3": 14,
        "USBDP": 15, "USBDM": 16, "3V3OUT": 17, "RESET": 19,
        "VCC": 20, "CBUS1": 22, "CBUS0": 23, "NC": 24,
        "AGND": 25, "TEST": 26, "OSCI": 27, "OSCO": 28,
    },
)

# 四個独立 op-amp. 標準 DIP-14 ピン配置.
LM324 = ChipModel(
    name="LM324",
    footprint="DIP-14",
    description="Quad single-supply op-amp.",
    pins={
        "OUT1": 1, "IN1_N": 2, "IN1_P": 3, "VCC": 4,
        "IN2_P": 5, "IN2_N": 6, "OUT2": 7,
        "OUT3": 8, "IN3_N": 9, "IN3_P": 10,
        "GND": 11, "IN4_P": 12, "IN4_N": 13, "OUT4": 14,
    },
)

# 555 timer (一個入り、DIP-8). 単安定/不安定マルチバイブレータ用.
NE555 = ChipModel(
    name="NE555",
    footprint="DIP-8",
    description="Single timer IC for monostable/astable circuits.",
    pins={
        "GND": 1, "TRIG": 2, "OUT": 3, "RESET": 4,
        "CTRL": 5, "THRES": 6, "DISCH": 7, "VCC": 8,
    },
)

# ATtiny85 8-pin MCU.
ATTINY85 = ChipModel(
    name="ATtiny85",
    footprint="DIP-8",
    description="Atmel 8-pin AVR MCU, 8KB flash.",
    pins={
        # PB5(RESET)=1, PB3=2, PB4=3, GND=4, PB0=5, PB1=6, PB2=7, VCC=8
        "RESET": 1, "PB5": 1, "PB3": 2, "PB4": 3, "GND": 4,
        "PB0": 5, "MOSI": 5, "PB1": 6, "MISO": 6,
        "PB2": 7, "SCK": 7, "VCC": 8,
    },
)

# ATmega328P (Arduino Uno の中身, DIP-28).
ATMEGA328P = ChipModel(
    name="ATmega328P",
    footprint="DIP-28",
    description="Arduino-compatible AVR MCU, 32KB flash, 28-pin DIP.",
    pins={
        "RESET": 1, "PC6": 1,
        "RX": 2, "PD0": 2, "TX": 3, "PD1": 3,
        "PD2": 4, "PD3": 5, "PD4": 6,
        "VCC": [7, 20], "GND": [8, 22], "AVCC": 20, "AREF": 21,
        "XTAL1": 9, "XTAL2": 10, "PD5": 11, "PD6": 12, "PD7": 13,
        "PB0": 14, "PB1": 15, "PB2": 16, "MOSI": 17, "PB3": 17,
        "MISO": 18, "PB4": 18, "SCK": 19, "PB5": 19,
        "PC0": 23, "PC1": 24, "PC2": 25, "PC3": 26,
        "SDA": 27, "PC4": 27, "SCL": 28, "PC5": 28,
    },
)

# PIC16F84A (古典的 8bit MCU, DIP-18). 既存 ne555.part.json 系の参考.
PIC16F84A = ChipModel(
    name="PIC16F84A",
    footprint="DIP-18",
    description="Microchip 18-pin 8-bit MCU, 1KB flash.",
    pins={
        "RA2": 1, "RA3": 2, "RA4_T0CKI": 3, "RA4": 3,
        "MCLR": 4, "RESET": 4, "GND": 5, "VSS": 5,
        "RB0_INT": 6, "RB0": 6, "RB1": 7, "RB2": 8, "RB3": 9,
        "RB4": 10, "RB5": 11, "RB6": 12, "RB7": 13,
        "VCC": 14, "VDD": 14, "OSC2": 15, "OSC1": 16,
        "RA0": 17, "RA1": 18,
    },
)

# 74HC595 8-bit shift register (DIP-16). examples/demo_board.pcb.json と整合.
HC74_595 = ChipModel(
    name="74HC595",
    footprint="DIP-16",
    description="8-bit serial-in parallel-out shift register with output latch.",
    pins={
        "QB": 1, "QC": 2, "QD": 3, "QE": 4, "QF": 5, "QG": 6, "QH": 7,
        "GND": 8, "QH_PRIME": 9, "SRCLR": 10, "SRCLK": 11, "RCLK": 12,
        "OE": 13, "SER": 14, "QA": 15, "VCC": 16,
    },
)
