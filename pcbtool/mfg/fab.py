"""mfg.fab — 製造発注用ファイルセット(Gerber/Drill/BOM/P&P) の一括出力.

公開API: FAB_FILENAMES, export_fab, fab_zip
依存:     core, pcb, mfg(gerber/drill/bom/placement)
不変条件: P 板.com 系日本 PCB ファブの慣習に合わせた拡張子セット (.GTL/.GBL/.GTO/...)
          で出力する。ZIP に固めれば各社の入稿フォームにそのまま投げられる。
          ファイル名は安全な ASCII のみ。
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from ..pcb import Board
from .gerber import export_gerber, layer_gerber, write_layer_gerber
from .drill import excellon_pth, excellon_npth, has_npth
from .bom import bom_csv
from .placement import pick_and_place

__all__ = ["FAB_FILENAMES", "export_fab", "fab_zip"]


# レイヤ名 → ファブ標準拡張子 (P 板.com / Gerbv / ほとんどの PCB house で通る)
FAB_FILENAMES = {
    "top":           ".GTL",        # Top Copper
    "bottom":        ".GBL",        # Bottom Copper
    "top_silk":      ".GTO",        # Top Silk Overlay
    "bottom_silk":   ".GBO",        # Bottom Silk Overlay
    "top_mask":      ".GTS",        # Top Solder Mask
    "bottom_mask":   ".GBS",        # Bottom Solder Mask
    "top_paste":     ".GTP",        # Top Paste (メタルマスク)
    "bottom_paste":  ".GBP",        # Bottom Paste
    "outline":       ".GKO",        # Keep-Out / Board Outline
    "edge_cuts":     ".GKO",
}


def export_fab(board: Board, outdir, *, prefix: str = "",
               include_paste: bool = True,
               include_bom: bool = True,
               include_pnp: bool = True) -> dict:
    """ファブ向けファイル一式を outdir に出力する。

    返り値: {"copper": [...], "silk": [...], "mask": [...], "paste": [...],
            "outline": "...", "drill": "...", "bom": "...", "pnp": "..."}。
    生成しなかったキーは存在しない。
    """
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    result: dict = {}

    # ----- 銅・シルク (gerber.export_gerber は既存。ファイル名は層名そのまま) -----
    written = export_gerber(board, out, prefix=prefix)
    # 層名 → ファイルパス
    by_layer: dict = {}
    for p in written:
        name = Path(p).stem
        if prefix and name.startswith(prefix):
            name = name[len(prefix):]
        by_layer[name] = Path(p)

    # ----- レジスト / メタルマスク / メタルマスクペースト をストリーム生成 -----
    # write_layer_gerber は file-like に直接書くので、文字列を全長保持しない。
    # 何も書かれなかった層は unlink で捨てる (旧来の文字列内検索より厳密)。
    derived = [("top_mask",), ("bottom_mask",)]
    if include_paste:
        derived += [("top_paste",), ("bottom_paste",)]
    for (layer,) in derived:
        p = out / f"{prefix}{layer}.gbr"
        with p.open("w", encoding="utf-8") as fp:
            has = write_layer_gerber(board, layer, fp)
        if has:
            by_layer[layer] = p
        else:
            p.unlink()

    # ----- 基板外形 (edge_cuts) — 直接 stream -----
    if board.outline and len(board.outline) >= 3:
        p = out / f"{prefix}edge_cuts.gbr"
        with p.open("w", encoding="utf-8") as fp:
            _write_outline_gerber(board, fp)
        by_layer["edge_cuts"] = p

    # ----- ファブ標準拡張子へリネーム/コピー (ファイル名変更のみ; 内容は再読込しない) -----
    # 有効な銅箔層で FAB_FILENAMES に無いもの (内層 inner1/2/...) が
    # あれば silent drop すると 4 層以上で入稿不能になるため、明示 fail させる。
    for layer, src in by_layer.items():
        ext = FAB_FILENAMES.get(layer)
        if not ext:
            ldef = board.stack.layer(layer)
            if ldef is not None and ldef.type.value == "copper":
                raise ValueError(
                    f"有効な銅箔層 {layer!r} の fab 拡張子マッピングがありません "
                    f"(FAB_FILENAMES を拡張するか、層名を top/bottom にしてください)")
            continue
        dst = out / f"{prefix or 'board'}{ext}"
        if src != dst:
            # rename = メタデータ更新のみ。read_text/write_text で全文ロードを避ける。
            src.replace(dst)
        result.setdefault(_role_of(layer), []).append(str(dst))

    # 単数役割は文字列に
    for k in ("outline",):
        if k in result and isinstance(result[k], list) and len(result[k]) == 1:
            result[k] = result[k][0]

    # ----- Drill (Excellon)。PTH と NPTH を分離 (NPTH があるときのみ別ファイル) -----
    # Excellon は通常 1 ファイル数 KB なので全文文字列でも問題ない。
    drill_path = out / f"{prefix or 'board'}.TXT"
    drill_path.write_text(excellon_pth(board), encoding="utf-8")
    result["drill"] = str(drill_path)
    if has_npth(board):
        npth_path = out / f"{prefix or 'board'}-NPTH.TXT"
        npth_path.write_text(excellon_npth(board), encoding="utf-8")
        result["drill_npth"] = str(npth_path)

    # ----- BOM / P&P (オプション) -----
    if include_bom:
        bom_path = out / f"{prefix or 'board'}_BOM.csv"
        bom_path.write_text(_bom_from_board(board), encoding="utf-8")
        result["bom"] = str(bom_path)
    if include_pnp:
        pnp_path = out / f"{prefix or 'board'}_PNP.csv"
        pnp_path.write_text(pick_and_place(board), encoding="utf-8")
        result["pnp"] = str(pnp_path)

    return result


def _write_outline_gerber(board: Board, out) -> None:
    """board.outline を file-like に直接 stream 書き出し (edge_cuts 用)."""
    from .gerber import _coord, _mm
    width_nm = 100_000
    out.write("G04 pcbtool Gerber RS-274X (Edge Cuts)*\n")
    out.write("G04 Layer: edge_cuts*\n")
    out.write("%FSLAX46Y46*%\n%MOMM*%\n")
    out.write(f"%ADD10C,{_mm(width_nm)}*%\n")
    out.write("D10*\n")
    pts = list(board.outline)
    if pts[0] != pts[-1]:
        pts = pts + [pts[0]]
    x0, y0 = pts[0]
    out.write(f"X{_coord(x0)}Y{_coord(y0)}D02*\n")
    for x, y in pts[1:]:
        out.write(f"X{_coord(x)}Y{_coord(y)}D01*\n")
    out.write("M02*\n")


def _role_of(layer: str) -> str:
    if "mask" in layer:
        return "mask"
    if "paste" in layer:
        return "paste"
    if "silk" in layer:
        return "silk"
    if layer in ("edge_cuts", "outline"):
        return "outline"
    return "copper"


def _bom_from_board(board: Board) -> str:
    """Board から (簡易) BOM CSV を直接作る。

    schematic 経由でない場合 (DSL builder 等) 用に、ComponentInst の value/footprint
    で集計するシンプル版。
    """
    import io
    import csv
    from collections import defaultdict
    groups = defaultdict(list)
    for c in board.components:
        key = (c.value or "", c.footprint or "")
        groups[key].append(c.designator)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Item", "Qty", "Value", "Footprint", "Designators"])
    for i, ((val, fp), desigs) in enumerate(sorted(groups.items()), 1):
        w.writerow([i, len(desigs), val, fp, " ".join(sorted(desigs))])
    return buf.getvalue()


def fab_zip(board: Board, outpath, *, prefix: str = "",
            include_paste: bool = True,
            include_bom: bool = False,
            include_pnp: bool = False) -> str:
    """Fab ファイル一式を 1 つの ZIP にまとめる。返り値: ZIP パス。

    既定では Gerber + Drill のみを含み、BOM / Pick&Place は除外する
    （P 板.com 等の「製造のみ」入稿の慣習に合わせる）。実装込みフロー
    では include_bom=True, include_pnp=True を明示的に渡す。"""
    import tempfile
    outpath = Path(outpath)
    outpath.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        files = export_fab(board, tmp, prefix=prefix or outpath.stem,
                           include_paste=include_paste,
                           include_bom=include_bom, include_pnp=include_pnp)
        # 平坦化: dict → ファイルリスト
        flat: list[str] = []
        for v in files.values():
            if isinstance(v, list):
                flat.extend(v)
            else:
                flat.append(v)
        with zipfile.ZipFile(outpath, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in flat:
                zf.write(f, arcname=Path(f).name)
    return str(outpath)
