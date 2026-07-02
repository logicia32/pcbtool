"""strategies.builtin — 既存 autoroute を包む実戦略（すぐレースできる基準群）。

公開API: なし（import 副作用で ROUTERS へ登録）
依存:     race(router) / autoroute / core(units)
いずれも `fn(board)` で board をその場配線する。グリッド迷路法(Dijkstra)を土台に、
順序ヒューリスティック・rip-up・自動 fanout・グリッド粒度を変えた variant。
"""
from __future__ import annotations

from ..autoroute import autoroute
from ..race import router
from ...core import to_internal as _ti


@router("greedy", desc="composite順・rip-upなし（最速・基準）")
def greedy(board):
    autoroute(board)


@router("greedy_len", desc="length順・rip-upなし")
def greedy_len(board):
    autoroute(board, priority="length")


@router("ripup", desc="composite順 + rip-up&retry 6round（現行既定）")
def ripup(board):
    autoroute(board, ripup=True, ripup_rounds=6)


@router("ripup_fanout", desc="rip-up + pad_pinch自動 via fanout")
def ripup_fanout(board):
    autoroute(board, ripup=True, ripup_rounds=6, auto_fanout=True)


@router("fine_grid", desc="rip-up + 12.5mil 細グリッド（脱出余地↑・遅い）")
def fine_grid(board):
    autoroute(board, ripup=True, ripup_rounds=6, grid=_ti(12.5, "mil"))
