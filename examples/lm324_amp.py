#!/usr/bin/env python3
"""lm324_amp — 「宣言 → 配置 → 自動配線 → DRC」を一気通貫で回す例.

同じ LM324 増幅回路（部品 7・ネット 6・接続 11）を 3 通りのやり方で組み、
配線が通った本数・DRC 違反・配置警告がどう変わるかを並べて表示する。

    python examples/lm324_amp.py

期待される出力（このリポジトリの現行コード）:
    ① 素朴なおまかせ配置   : routed  9/11  DRC 3  placement_warn 2
    ② 配置を手で導く       : routed  7/11  DRC 0  placement_warn 0
    ③ 配置を導き + rip-up  : routed 11/11  DRC 0  placement_warn 0

「本数」= 結線の単位（2 端子区間）の数。6 ネットが 11 区間に分かれる
（VCC=2, GND=3, VIN=1, NEG=2, VOUT=2, POS=1）。
"""
from __future__ import annotations

from pathlib import Path
import sys

# パッケージを直接動かせるようパスを通す
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pcbtool import dsl                            # noqa: E402
from pcbtool.chips import LM324                    # noqa: E402

# 各部品の明示配置（②③で使う。70 x 50 mm 基板の内側に余裕を持たせた座標）
PLACEMENT = {
    "U1": (40, 25), "J1": (10, 25), "C2": (24, 25),
    "R1": (26, 33), "R2": (26, 17), "R3": (56, 30), "C1": (56, 20),
}


def make_circuit(*, guided: bool):
    """LM324 増幅回路を宣言する。guided=True なら明示座標で配置する。"""
    c = dsl.Circuit("LM324_Amp")
    at = (lambda d: dict(at_mm=PLACEMENT[d])) if guided else (lambda d: {})

    u1 = c.add_chip("U1", LM324, **at("U1"))
    r1 = c.add("R1", fp="R0805", value="10k",   **at("R1"))   # 入力抵抗
    r2 = c.add("R2", fp="R0805", value="22k",   **at("R2"))   # 帰還抵抗
    r3 = c.add("R3", fp="R0805", value="10k",   **at("R3"))   # バイアス
    c1 = c.add("C1", fp="C0603", value="100nF", **at("C1"))   # 電源デカップリング
    c2 = c.add("C2", fp="C0603", value="10uF",  **at("C2"))   # 入力カップリング
    j1 = c.add("J1", fp="HDR1x4", value="IO",   **at("J1"))   # 外部 IO ヘッダ

    c.net("VCC",  u1.VCC,  c1[1], j1[1])
    c.net("GND",  u1.GND,  c1[2], c2[2], j1[4])
    c.net("VIN",  j1[2],   c2[1])
    c.net("NEG",  r1[2],   r2[1], u1.IN1_N)       # 反転入力
    c.net("VOUT", u1.OUT1, r2[2], j1[3])          # 出力
    c.net("POS",  u1.IN1_P, r3[1])                # 非反転入力
    c.net_class("POWER", "VCC", "GND", width="20mil", clearance="12mil")
    return c


def run(label, *, guided, outline, ripup, layout=None, layout_kwargs=None):
    c = make_circuit(guided=guided)
    kwargs = dict(autoroute_board=True, drc=True, outline_mm=outline,
                  autoroute_kwargs=dict(ripup=True) if ripup else {})
    if layout:
        kwargs["layout"] = layout
        kwargs["layout_kwargs"] = layout_kwargs or {}
    r = c.build(**kwargs)
    warn = len(getattr(r, "placement_issues", []) or [])
    total = r.routed + r.remaining
    print(f"{label:22s}: routed {r.routed:2d}/{total}  DRC {len(r.drc_issues)}  "
          f"placement_warn {warn}")
    return r


if __name__ == "__main__":
    print("== LM324 増幅回路: 宣言 → 配置 → 自動配線 → DRC ==")
    run("① 素朴なおまかせ配置", guided=False, outline=(80, 60), ripup=False,
        layout="grid", layout_kwargs=dict(spacing_mm=12.0, origin_mm=(10.0, 10.0)))
    run("② 配置を手で導く",     guided=True,  outline=(70, 50), ripup=False)
    run("③ 配置を導き + rip-up", guided=True, outline=(70, 50), ripup=True)
