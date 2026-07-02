"""mfg.drill — Board から Excellon NC ドリルファイルを生成.

公開API: excellon, export_drill
依存:     core, pcb
不変条件: 穴(ビアの hole>0 と THT パッドの hole>0)を径ごとにツール(T01..)へまとめる。
          単位は METRIC・座標は小数点付き mm（形式の曖昧さを避けるため明示的に小数を書く）。
"""
from __future__ import annotations

from pathlib import Path

from ..pcb import Board

__all__ = ["excellon", "export_drill"]


def _mm(nm: int) -> str:
    return f"{nm / 1e6:.3f}"


def _holes(board: Board, plated: bool = True) -> list:
    """(hole径nm, 位置) のリスト。plated=True で PTH (ビアと plated パッド)、
    plated=False で NPTH (pad.plated==False) を返す。"""
    out = []
    if plated:
        for v in board.of_kind("via"):
            if v.hole > 0:
                out.append((v.hole, v.at))
    for inst in board.components:
        for pad in inst.pads:
            if pad.hole <= 0:
                continue
            if bool(pad.plated) == plated:
                out.append((pad.hole, inst.pad_world(pad)))
    return out


def _excellon_text(holes: list, *, header_label: str) -> str:
    diameters = sorted({d for d, _ in holes})
    tool = {d: i + 1 for i, d in enumerate(diameters)}
    out = ["M48", f"; pcbtool NC Drill ({header_label})", "METRIC"]
    for d in diameters:
        out.append(f"T{tool[d]:02d}C{_mm(d)}")
    out.append("%")
    out.append("G90")            # 絶対座標
    for d in diameters:
        out.append(f"T{tool[d]:02d}")
        for hd, (x, y) in holes:
            if hd == d:
                out.append(f"X{_mm(x)}Y{_mm(y)}")
    out.append("T00")
    out.append("M30")
    return "\n".join(out) + "\n"


def excellon(board: Board) -> str:
    """旧 API 互換: PTH + NPTH を 1 ファイルにまとめる (混在は古い慣習)。"""
    holes = _holes(board, plated=True) + _holes(board, plated=False)
    return _excellon_text(holes, header_label="PTH+NPTH")


def excellon_pth(board: Board) -> str:
    """PTH (plated through-hole + via) のみ。"""
    return _excellon_text(_holes(board, plated=True), header_label="PTH")


def excellon_npth(board: Board) -> str:
    """NPTH (non-plated, 機構穴/固定穴) のみ。"""
    return _excellon_text(_holes(board, plated=False), header_label="NPTH")


def has_npth(board: Board) -> bool:
    return len(_holes(board, plated=False)) > 0


def export_drill(board: Board, path) -> str:
    Path(path).write_text(excellon(board), encoding="utf-8")
    return str(path)
