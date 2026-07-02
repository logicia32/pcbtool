"""ゼロから簡単な LED 基板を作るデモ。

回路: VIN → R1 (電流制限) → D1 (LED) → GND
40mm x 25mm の 2 層基板に 4 コンポーネントを置いて autoroute する。

実行:
    python examples/demo_led.py
    python -m pcbtool.gui open examples/demo_led.pcb.json
"""
from pathlib import Path

from pcbtool.core import to_internal as _ti
from pcbtool import pcb as P
from pcbtool.pcb import io

mil = lambda v: _ti(v, "mil")
mm = lambda v: _ti(v, "mm")


def step(n, title):
    print()
    print("=" * 60)
    print(f"Step {n}: {title}")
    print("=" * 60)


# --------------------------------------------------------------------------
step(1, "空の 2 層基板を作る")
b = P.Board("demo_led", stack=P.LayerStack.two_layer())
print(f"  Board name : {b.name}")
print(f"  Layers     : {[L.name for L in b.stack.copper]}")

# --------------------------------------------------------------------------
step(2, "外形 40mm x 25mm を描く")
b.outline = [
    (0, 0),
    (mm(40), 0),
    (mm(40), mm(25)),
    (0, mm(25)),
]
print(f"  Vertices   : {len(b.outline)}")
print(f"  Size       : 40mm x 25mm")

# --------------------------------------------------------------------------
step(3, "部品を配置")

# J1: 電源入力ヘッダ (2pin, 2.54mm pitch, through-hole)
b.add(P.ComponentInst("J1", "HDR-2P", at=(mm(5), mm(12.5)), pads=[
    P.Pad("1", at=(0, mm(-1.27)), size=(mm(1.6), mm(1.6)),
          hole=mm(0.9), layer="multi", net="VIN"),
    P.Pad("2", at=(0, mm(1.27)), size=(mm(1.6), mm(1.6)),
          hole=mm(0.9), layer="multi", net="GND"),
]))
print(f"  J1 power header at (5, 12.5)mm  — VIN/GND")

# R1: 0805 SMD 抵抗 (電流制限)
b.add(P.ComponentInst("R1", "R0805", at=(mm(15), mm(12.5)), pads=[
    P.Pad("1", at=(mm(-1.0), 0), size=(mm(1.2), mm(1.2)),
          layer="top", net="VIN"),
    P.Pad("2", at=(mm(1.0), 0), size=(mm(1.2), mm(1.2)),
          layer="top", net="A"),
]))
print(f"  R1 0805 SMD at (15, 12.5)mm     — VIN→A")

# D1: LED SMD (極性付)
b.add(P.ComponentInst("D1", "LED0805", at=(mm(25), mm(12.5)), pads=[
    P.Pad("1", at=(mm(-1.0), 0), size=(mm(1.2), mm(1.4)),
          layer="top", net="A"),
    P.Pad("2", at=(mm(1.0), 0), size=(mm(1.2), mm(1.4)),
          layer="top", net="GND"),
]))
print(f"  D1 LED SMD at (25, 12.5)mm      — A→GND")

# J2: GND テスト端子 (mounting hole 兼用)
b.add(P.ComponentInst("J2", "TP", at=(mm(35), mm(12.5)), pads=[
    P.Pad("1", at=(0, 0), size=(mm(2.5), mm(2.5)),
          hole=mm(1.0), layer="multi", net="GND"),
]))
print(f"  J2 GND TP at (35, 12.5)mm        — GND")

print(f"  Total components: {len(b.components)}")

# --------------------------------------------------------------------------
step(4, "ratsnest (配線前) を確認")
rn = P.ratsnest(b)
print(f"  Unconnected pairs: {len(rn)}")
for r in rn:
    print(f"    [{r.net}] {r.a} ↔ {r.b}  ({r.length / 25400:.0f} mil)")

# --------------------------------------------------------------------------
step(5, "autoroute 実行")
res = P.autoroute(b, ripup=True, ripup_rounds=3)
print(f"  Routed     : {res.routed}")
print(f"  Remaining  : {res.remaining}")
print(f"  Failed     : {len(res.failed)}")
print(f"  Tracks     : {len(b.of_kind('track'))}")
print(f"  Vias       : {len(b.of_kind('via'))}")
for fc in res.failed:
    print(f"    FAIL: {fc}")

# --------------------------------------------------------------------------
step(6, "DRC")
issues = P.run_drc(b)
print(f"  Issues     : {len(issues)}")
for iss in issues[:5]:
    print(f"    {iss}")

# --------------------------------------------------------------------------
step(7, "保存")
out_path = str(Path(__file__).with_name("demo_led.pcb.json"))
io.save(b, out_path)
print(f"  Saved      : {out_path}")

print()
print("=" * 60)
print("完成! GUI で開く:")
print(f"  python -m pcbtool.gui open {out_path}")
print("=" * 60)
