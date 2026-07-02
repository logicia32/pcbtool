"""cli.commands.route_cmds — 配線コマンド（手動配線 / ラッツネスト / オートルート）.

公開: pcb-track / pcb-via / ratsnest / autoroute
依存: pcb(io/objects/routing/autoroute), cli.history, cli.framework
"""
from __future__ import annotations

from ...core import format_length as fl
from ...pcb import io, Track, Via, ratsnest as calc_ratsnest, autoroute as run_autoroute
from .. import history
from ..framework import command, mil_xy, mil


@command("pcb-track", "トラック(配線)を1本追加")
def pcb_track(a):
    history.record(a.file)
    b = io.load(a.file)
    b.add(Track(start=mil_xy(a.start), end=mil_xy(a.end),
                width=mil(a.width), layer=a.layer, net=a.net))
    io.save(b, a.file)
    print(f"トラック追加: {a.layer} {a.start}->{a.end} w={a.width}mil net={a.net}")
pcb_track.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--start", required=True), p.add_argument("--end", required=True),
    p.add_argument("--width", type=float, default=10),
    p.add_argument("--layer", default="top"), p.add_argument("--net", default=""))


@command("pcb-via", "ビアを1本追加")
def pcb_via(a):
    history.record(a.file)
    b = io.load(a.file)
    b.add(Via(at=mil_xy(a.at), diameter=mil(a.diameter), hole=mil(a.hole),
              from_layer=a.from_layer, to_layer=a.to_layer, net=a.net))
    io.save(b, a.file)
    print(f"ビア追加: @{a.at} d={a.diameter}/h={a.hole}mil net={a.net}")
pcb_via.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--at", required=True),
    p.add_argument("--diameter", type=float, default=28),
    p.add_argument("--hole", type=float, default=16),
    p.add_argument("--from-layer", dest="from_layer", default="top"),
    p.add_argument("--to-layer", dest="to_layer", default="bottom"),
    p.add_argument("--net", default=""))


@command("ratsnest", "未配線接続(ラッツネスト)を表示")
def ratsnest(a):
    rn = calc_ratsnest(io.load(a.file))
    if not rn:
        print("未配線接続なし（全結線済み）"); return
    print(f"未配線接続: {len(rn)} 本")
    for r in sorted(rn, key=lambda r: (r.net, r.length)):
        print(f"  {r.net:8} ({fl(r.a[0])},{fl(r.a[1])}) - "
              f"({fl(r.b[0])},{fl(r.b[1])})  長さ {fl(r.length)}")
pcb_ratsnest = ratsnest
ratsnest.configure = lambda p: p.add_argument("file")


@command("autoroute", "未配線をグリッド迷路法で自動配線")
def autoroute(a):
    history.record(a.file)
    b = io.load(a.file)
    res = run_autoroute(
        b,
        width=mil(a.width) if a.width else None,
        clearance=mil(a.clearance) if a.clearance else None,
        grid=mil(a.grid) if a.grid else None,
    )
    io.save(b, a.file)
    print(f"オートルート: 配線成功 {res.routed} 本 / 失敗 {res.remaining} 本"
          + (f"  ({res.note})" if res.note else ""))
    for net, pa, pb in res.failed:
        print(f"  失敗: {net} ({fl(pa[0])},{fl(pa[1])})-({fl(pb[0])},{fl(pb[1])})")
autoroute.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--width", type=float, help="配線幅(mil)。省略時はルール"),
    p.add_argument("--clearance", type=float, help="クリアランス(mil)。省略時はルール"),
    p.add_argument("--grid", type=float, help="配線グリッド(mil)。既定25"))
