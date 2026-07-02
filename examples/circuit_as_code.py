#!/usr/bin/env python3
"""circuit_as_code — 「Pythonテキストで回路を書く → PCB を完成させる」エンドツーエンド例.

実行:
    python examples/circuit_as_code.py            # 生成 + 結果を表示
    python -m pcbtool.gui open examples/lm324_amp.pcb.json   # GUI で見る

このスクリプトは Zenn 記事「Python で回路を書く」が指摘した問題（外部 CAD 依存・
中継ファイル多数）に対する pcbtool の回答です。
  - 外部依存ゼロ (純 Python + PySide6)
  - 中継ファイル無し (この 1 ファイルから直接 PCB JSON が出る)
  - 配線・DRC・保存まで 1 メソッド (Circuit.build) で完遂
  - すべて整数 nm 座標、JSON 形式は git diff で追跡可能
"""
from __future__ import annotations

from pathlib import Path
import sys

# パッケージを直接動かせるようパスを通す
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pcbtool import dsl                            # noqa: E402
from pcbtool.chips import LM324                    # noqa: E402

# -------------------------------------------------------------------
# 回路宣言: LM324 ベースのシンプル増幅器 (1ch op-amp として A 系のみ使用)
# -------------------------------------------------------------------
c = dsl.Circuit("LM324_Amplifier")

# 部品: ChipModel を使うと VCC/GND/IN1_P 等の論理ピン名で配線できる。
u1 = c.add_chip("U1", LM324)
r1 = c.add("R1", fp="R0805", value="10k")          # 入力抵抗
r2 = c.add("R2", fp="R0805", value="22k")          # 帰還抵抗
r3 = c.add("R3", fp="R0805", value="10k")          # バイアス
c1 = c.add("C1", fp="C0603", value="100nF")        # 電源デカップリング
c2 = c.add("C2", fp="C0603", value="10uF")         # 入力カップリング
j1 = c.add("J1", fp="HDR1x4", value="IO")          # 外部 IO ヘッダ

# ネット結線 (論理ピン名でデータシート参照不要)
c.net("VCC", u1.VCC, c1[1], j1[1])
c.net("GND", u1.GND, c1[2], c2[2], j1[4])
c.net("VIN", j1[2], c2[1])
c.net("NEG", r1[2], r2[1], u1.IN1_N)               # 反転入力
c.net("VOUT", u1.OUT1, r2[2], j1[3])               # 出力
c.net("POS", u1.IN1_P, r3[1])                      # 非反転入力

# ネットクラス: POWER ネットは太く広く (20mil 線幅, 12mil クリアランス)
c.net_class("POWER", "VCC", "GND",
            width="20mil", clearance="12mil",
            description="電源ライン")

# -------------------------------------------------------------------
# 完成: 配置 → 配線 → DRC → 保存（すべて 1 メソッド）
# -------------------------------------------------------------------
result = c.build(
    layout="grid",
    layout_kwargs=dict(spacing_mm=12.0, origin_mm=(10.0, 10.0)),
    autoroute_board=True,
    drc=True,
    outline_mm=(80.0, 60.0),
    save_to=str(Path(__file__).resolve().parent / "lm324_amp.pcb.json"),
)

# -------------------------------------------------------------------
# サマリ
# -------------------------------------------------------------------
print()
print(f"== {c.name} ==")
print(c.summary())
total_nets = sum(len(s) for s in c._nets.values())
print(f"ピン総数: {total_nets} 接続")
print()
print(f"配線: 成功 {result.routed} / 残 {result.remaining}  ({len(result.failed)} 失敗)")
print(f"DRC違反: {len(result.drc_issues)} 件")
for iss in result.drc_issues[:5]:
    print(f"  - {iss}")
print(f"保存先: {result.saved_to}")
print()
print("GUIで確認:")
print(f"  python -m pcbtool.gui open {result.saved_to}")
