"""strategies.experimental — これから実装するアルゴリズムのプラグイン枠。

各関数は `fn(board)` で board をその場配線する契約。現状は未実装で NotImplementedError
を投げる（レース表には note 付きで並び、枠の存在が見える）。実装したらこのファイルから
独立ファイルへ昇格してよい。狙う着想を docstring に明記しておく。
"""
from __future__ import annotations

from ..race import router


@router("tsp_order", desc="巡回セールスマン的にネット順序を最適化してから配線")
def tsp_order(board):
    # 着想: ratsnest エッジ/端子を空間ツアー(最近傍 or 2-opt)で並べ、
    #       局所性の高い順に逐次配線して交差・渋滞を減らす。
    #       → autoroute に order フック追加が前提。
    raise NotImplementedError("tsp_order: ネット順序を TSP で最適化（未実装）")


@router("ga_order", desc="遺伝的アルゴリズムでネット順序を進化的に探索")
def ga_order(board):
    # 着想: 個体=ネット順序の並び。適応度=配線率(↑)・総長(↓)・DRC(0)。
    #       交叉(順序交叉OX)+突然変異(swap)で世代更新、最良順序で最終配線。
    raise NotImplementedError("ga_order: GA でネット順序探索（未実装）")


@router("density", desc="密度マップで混雑を予測し低密度経路へ誘導")
def density(board):
    # 着想: グリッドごとに通過ネット数の推定密度を持ち、混雑セルの通過コストを
    #       上げる(負congestion)。反復で density を更新 → PathFinder 系の核。
    raise NotImplementedError("density: 密度ベース congestion 配線（未実装）")


@router("shove", desc="押しのけ配線（既設トラックを動かして経路を確保）")
def shove(board):
    # 着想: rip-up が「剥がして再配線」なのに対し、shove は既設トラックを横へ
    #       押しのけて隙間を作る。pad escape と高密度域で強い。
    raise NotImplementedError("shove: 押しのけ(shove)配線（未実装）")


@router("ml_cost", desc="学習したコスト関数で経路探索を誘導（ML）")
def ml_cost(board):
    # 着想: 過去のレース結果から「通りやすさ」を回帰し、A* のヒューリスティック/
    #       セルコストに反映。まずは線形モデル、のちに勾配ブースティング等。
    raise NotImplementedError("ml_cost: 学習コスト関数で誘導（未実装）")
