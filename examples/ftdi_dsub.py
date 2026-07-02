#!/usr/bin/env python3
"""ftdi_dsub — FT232RL ↔ DE-9 コネクタの USB-TTL UART アダプタ自動生成.

これは「FT232 と DSUB の変換基板を、宣言からガーバーまで通す」
というワークフローのデモ用サンプルです。

⚠ 注意 (本物の RS-232 ではない):
  - FT232RL の UART は **TTL レベル** (0V/3.3V or 0V/5V)。
  - 本サンプルは TTL UART を DE-9 コネクタ形状で外出しするだけで、
    **EIA RS-232 規格 (±5〜±15V) には準拠しない**。
  - 実際に PC の RS-232 ポートや遠距離通信に繋ぐなら MAX3232 等の
    レベルシフタを追加する必要がある。
  - 用途想定: ターゲット機器の TTL UART を DE-9 で物理化する開発アダプタ。

実装メモ:
  - FT232RL ピン: VCC=20, VCCIO=4, 3V3OUT=17, GND=7/18/21, AGND=25, TEST=26(GND必須),
                  USBDP=15, USBDM=16, TXD=1, RXD=5, RTS=3, CTS=11, DTR=2, DSR=9,
                  DCD=10, RI=6, CBUS0/TXLED#=23, CBUS1/RXLED#=22.
  - USBDP/USBDM は内部 27Ω 直列を持つため外部直列抵抗は不要 (FTDI DS_FT232R)。
  - DSUB-9 / MOUNT-M3 の機構穴は NPTH (メッキなし) に設定済み。
  - 入稿先: P 板.com 等。生成 ZIP をフォームに上げる想定。
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pcbtool import dsl                        # noqa: E402
from pcbtool.chips import FT232RL              # noqa: E402
from pcbtool.mfg import fab_zip                # noqa: E402

OUT = Path(__file__).resolve().parent

# ============================================================================
# 回路: USB (Mini-B) → FT232RL → DSUB-9 (TTL レベル UART で接続)
# ============================================================================
c = dsl.Circuit("FTDI232_DSUB9")

# --- 部品 (基板外形 80x55mm。コネクタはエッジスナップで自動端寄せ) ----
# U1 は ChipModel 経由で論理ピン名 (VCC/GND/TXD…) を使えるようにする。
# コネクタ: edge="left"/"right" でフットプリント bbox を考慮して端面が
# 基板外形にぴったり収まる位置へ自動配置される (D-Sub の D 字シルクも含めて)。
u1 = c.add_chip("U1", FT232RL, at_mm=(38, 28))
j1 = c.add("J1", fp="USB-Mini-B", value="USB",
           edge="left",  edge_offset_mm=2, along_mm=28)
j2 = c.add("J2", fp="DSUB-9",     value="DE-9F",
           edge="right", edge_offset_mm=2, along_mm=28)

# パスコン (U1 の上下、bbox 外に出す)
# U1 の SSOP-28 は約 10x8mm。パスコンは ±9mm 程度離す。
c1 = c.add("C1", fp="C0603", value="100nF", at_mm=(33, 38))   # U1 VCC
c2 = c.add("C2", fp="C0603", value="100nF", at_mm=(38, 38))   # U1 VCCIO
c3 = c.add("C3", fp="C0603", value="100nF", at_mm=(43, 38))   # 3V3
c4 = c.add("C4", fp="C0603", value="10uF",  at_mm=(20, 38))   # USB バルク

# LED 表示 (LED と R を横に並べた回路。間隔 4mm でテキスト bbox とも干渉しない)
ledtx = c.add("D1", fp="LED-0805", value="LED_TX", at_mm=(28, 16))
r1 = c.add("R1", fp="R0805",    value="470",    at_mm=(28, 11))   # LED_TX 電流制限
ledrx = c.add("D2", fp="LED-0805", value="LED_RX", at_mm=(48, 16))
r2 = c.add("R2", fp="R0805",    value="470",    at_mm=(48, 11))   # LED_RX 電流制限

# 取付穴 4 隅
h1 = c.add("H1", fp="MOUNT-M3", at_mm=(3,  3))
h2 = c.add("H2", fp="MOUNT-M3", at_mm=(77, 3))
h3 = c.add("H3", fp="MOUNT-M3", at_mm=(3,  52))
h4 = c.add("H4", fp="MOUNT-M3", at_mm=(77, 52))

# --- 電源系 -------------------------------------------------------------
# 論理ピン名で参照 (データシート番号を覚える必要なし)。FT232RL は VCC/VCCIO/
# 3V3OUT/GND/AGND/TEST が ChipModel に定義済み。u1.GND は 3 パッドの PinGroup。
c.net("VBUS",  j1[1], c4[1], u1.VCC, c1[1])
c.net("3V3",   u1["3V3OUT"], c3[1], c2[1], u1.VCCIO)   # "3V3OUT" は数字開始のため [] で
c.net("GND",
      j1[5], j1["S1"], j1["S2"], j1["S3"], j1["S4"],
      u1.GND, u1.AGND, u1.TEST,                  # GND は 3 パッド自動展開
      c1[2], c2[2], c3[2], c4[2],
      ledtx[2], ledrx[2],
      j2[5])

# --- USB データライン ---------------------------------------------------
# FT232R は USBDP/USBDM に内部直列抵抗を持つため、外部 27Ω は不要。
c.net("USBDP", j1[3], u1.USBDP)
c.net("USBDM", j1[2], u1.USBDM)

# --- UART → DSUB-9 (TTL レベル) -----------------------------------------
# DSUB-9 (DCE): 1=DCD, 2=RXD, 3=TXD, 4=DTR, 5=GND, 6=DSR, 7=RTS, 8=CTS, 9=RI
c.net("TXD",  u1.TXD,  j2[3])
c.net("RXD",  u1.RXD,  j2[2])
c.net("RTS",  u1.RTS,  j2[7])
c.net("CTS",  u1.CTS,  j2[8])
c.net("DTR",  u1.DTR,  j2[4])
c.net("DSR",  u1.DSR,  j2[6])
c.net("DCD",  u1.DCD,  j2[1])
c.net("RI",   u1.RI,   j2[9])

# --- LED 表示 -----------------------------------------------------------
# CBUS0=TXLED#, CBUS1=RXLED# が既定 (active-low)。
# VBUS → LED アノード → 抵抗 → CBUS ピン (LOW で光る)。
c.net("LED_TX_K", u1.CBUS0, r1[1])
c.net("LED_RX_K", u1.CBUS1, r2[1])
c.net("LED_TX_A", r1[2], ledtx[1])
c.net("LED_RX_A", r2[2], ledrx[1])

# --- ネットクラス: 電源系を太く -----------------------------------------
c.net_class("POWER", "VBUS", "3V3", "GND",
            width="15mil", clearance="10mil",
            description="USB+3.3V+GND")

# ============================================================================
# ビルド: 配置 → 配線 → DRC → 保存
# ============================================================================
result = c.build(
    # コネクタは edge=、それ以外は at_mm 明示なので layout は呼ばれない
    autoroute_board=True,
    drc=True,
    outline_mm=(80.0, 55.0),
    # 2 層基板の裏面に GND ベタを敷く: 配線できなかった GND セグメントは
    # ベタ経由で物理的に導通する (ratsnest 上は別カウントとして残り得る)
    gnd_pour_layer="bottom",
    # Phase A (v0.17): SSOP-28 の GND ピンを via fanout で逃がす。
    # SSOP 0.65mm ピッチでは隣接 pin が他ネットで囲まれて Dijkstra 単独では
    # escape できない (pad_pinch)。pin 7 は chip 左側 (West)、18/21/25/26 は
    # 右側 (East) に距離 1.5mm の via を打ち、ベタ経由で GND を結ぶ。
    autoroute_kwargs={
        "ripup": True,
        "ripup_rounds": 3,
        "hints": {
            "via_fanout": [
                {"pad": "U1.7",  "direction": "W", "distance_mm": 1.5},
                {"pad": "U1.18", "direction": "E", "distance_mm": 1.5},
                {"pad": "U1.21", "direction": "E", "distance_mm": 1.5},
                {"pad": "U1.25", "direction": "E", "distance_mm": 1.5},
                {"pad": "U1.26", "direction": "E", "distance_mm": 1.5},
            ],
        },
    },
    save_to=str(OUT / "ftdi_dsub.pcb.json"),
    render_to=str(OUT / "ftdi_dsub.png"),         # 目視確認用 PNG
)

print(f"\n== {c.name} ==")
print(c.summary())
print(f"配線: 成功 {result.routed} / 残 {result.remaining}  ({len(result.failed)} 失敗)")
print(f"DRC違反: {len(result.drc_issues)} 件")
for iss in result.drc_issues[:5]:
    print(f"  - {iss}")
print(f"配置警告: {len(result.placement_issues)} 件")
for iss in result.placement_issues[:5]:
    print(f"  - {iss}")
if result.failed:
    print(f"\n配線失敗の内訳 (次手を判断するための情報):")
    for fc in result.failed[:8]:
        print(f"  - {fc}")
    if len(result.failed) > 8:
        print(f"  ... 他 {len(result.failed) - 8} 件")
print(f"\nPCB JSON: {result.saved_to}")

# ============================================================================
# Fab ZIP 出力 (P 板.com 入稿用)
# ============================================================================
zip_path = OUT / "ftdi_dsub_fab.zip"
fab_zip(result.board, zip_path, prefix="ftdi_dsub")
print(f"\nFab ZIP: {zip_path}")
import zipfile
with zipfile.ZipFile(zip_path) as zf:
    print(f"  含まれるファイル: {len(zf.namelist())} 件")
    for name in sorted(zf.namelist()):
        info = zf.getinfo(name)
        print(f"    {name}: {info.file_size} bytes")

print(f"\nレイアウト画像: {result.rendered_to}")

print(f"\nGUI で確認:")
print(f"  python -m pcbtool.gui open {result.saved_to}")
