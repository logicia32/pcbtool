"""pcb.race — ルーティング・アルゴリズムのレース基盤。

公開API: router, ROUTERS, race, measure, RaceEntry, format_leaderboard
依存:     board / routing(ratsnest) / drc(run_drc) / objects、外部: なし（標準ライブラリのみ）
不変条件: 戦略は「未配線の Board を受け取り、その場で配線して None を返す」ブラックボックス。
          中身のアルゴリズム（Dijkstra / GA / TSP / shove / 密度 …）は問わない。各戦略は
          盤の deepcopy 上で **1つずつ** 走らせ、時間と品質を測る（同時実行はしない）。
          品質指標はアルゴリズム非依存（ratsnest 残数・DRC 件数・via 数・総配線長）。

戦略の登録は `@router("名前", desc="…")`。`pcb/strategies/` に置いたファイルは
import 時に自動収集される（drop-in）。新アルゴリズム追加＝ファイルを足すだけ。
"""
from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass

from .board import Board
from .routing import ratsnest
from .drc import run_drc

__all__ = ["router", "ROUTERS", "race", "measure", "RaceEntry",
           "format_leaderboard"]

# 名前 -> (関数, 説明)
ROUTERS: dict[str, tuple] = {}


def router(name: str, *, desc: str = ""):
    """戦略を ROUTERS に登録するデコレータ。fn(board)->None でその場配線する。"""
    def deco(fn):
        if name in ROUTERS:
            raise ValueError(f"router 名が重複: {name!r}")
        ROUTERS[name] = (fn, desc)
        fn._race_name = name
        return fn
    return deco


@dataclass
class RaceEntry:
    name: str
    seconds: float
    routed: int
    total: int
    drc: int
    vias: int
    tracks: int
    wirelength_mm: float
    error: str = ""

    @property
    def pct(self) -> float:
        return 100.0 * self.routed / self.total if self.total else 0.0


def _wirelength_mm(board: Board) -> float:
    total = 0.0
    for t in board.of_kind("track"):
        (x1, y1), (x2, y2) = t.start, t.end
        total += math.hypot(x2 - x1, y2 - y1)
    return total / 1_000_000.0      # nm -> mm


def measure(name: str, board: Board) -> RaceEntry:
    """戦略 name を board の deepcopy 上で1回走らせ、計時して指標を返す。

    例外は握って error に格納（レースを止めない）。total は配線前 ratsnest 数。
    """
    fn, _desc = ROUTERS[name]
    work = copy.deepcopy(board)
    total = len(ratsnest(work))
    err = ""
    t0 = time.perf_counter()
    try:
        fn(work)
    except Exception as e:                       # noqa: BLE001 — レース継続のため握る
        err = f"{type(e).__name__}: {e}"
    seconds = time.perf_counter() - t0
    remaining = len(ratsnest(work))
    routed = total - remaining
    drc = len(run_drc(work))
    vias = len(work.of_kind("via"))
    tracks = len(work.of_kind("track"))
    return RaceEntry(name, seconds, routed, total, drc, vias, tracks,
                     _wirelength_mm(work), err)


def race(board: Board, names: list[str] | None = None,
         *, on_entry=None) -> list[RaceEntry]:
    """登録戦略を1つずつ走らせ、RaceEntry のリストを返す（順序は names 通り）。

    names=None なら ROUTERS 全件。on_entry(entry) があれば各完了時に呼ぶ（進捗表示用）。
    """
    names = names if names is not None else list(ROUTERS)
    out = []
    for n in names:
        if n not in ROUTERS:
            raise KeyError(f"未登録の戦略: {n!r}（登録済: {list(ROUTERS)}）")
        e = measure(n, board)
        out.append(e)
        if on_entry:
            on_entry(e)
    return out


def format_leaderboard(entries: list[RaceEntry], *, sort: str = "quality") -> str:
    """順位表を文字列化。sort='quality'（配線率↓→時間↑）または 'time'（時間↑）。"""
    # エラー（未実装・例外）は指標が無いので常に最下位へ沈める。
    def q_key(e):
        return (bool(e.error), -e.pct, e.drc, e.seconds, e.wirelength_mm)

    def t_key(e):
        return (bool(e.error), e.seconds)
    key = t_key if sort == "time" else q_key
    ranked = sorted(entries, key=key)
    head = (f"{'#':>2} {'strategy':<16} {'routed':>9} {'%':>5} "
            f"{'DRC':>4} {'via':>4} {'trk':>4} {'len(mm)':>8} {'sec':>7}  note")
    lines = [head, "-" * len(head)]
    for i, e in enumerate(ranked, 1):
        note = e.error if e.error else ("DRC!" if e.drc else "")
        lines.append(
            f"{i:>2} {e.name:<16} {e.routed:>4}/{e.total:<4} {e.pct:>4.0f}% "
            f"{e.drc:>4} {e.vias:>4} {e.tracks:>4} {e.wirelength_mm:>8.1f} "
            f"{e.seconds:>7.2f}  {note}")
    return "\n".join(lines)
