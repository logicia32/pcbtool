"""cli.history — Undo 用スナップショット（CLI はステートレスなのでファイルで履歴を持つ）.

公開API: record, undo, depth
依存:     （標準ライブラリのみ）
不変条件: 変更系コマンドは実行前に record(path) を呼ぶ。スナップショットは対象ファイルと同じ
          ディレクトリの .pcbtool_history/<filename>/NNNN.snap に保存。undo は最新を復元して削除。
          直近 MAX_DEPTH 件のみ保持する。
"""
from __future__ import annotations

import shutil
from pathlib import Path

__all__ = ["record", "undo", "depth"]

DIRNAME = ".pcbtool_history"
MAX_DEPTH = 30


def _hist_dir(path) -> Path:
    p = Path(path)
    return p.parent / DIRNAME / p.name


def _snaps(path) -> list:
    d = _hist_dir(path)
    return sorted(d.glob("*.snap")) if d.exists() else []


def record(path) -> None:
    """変更前の状態を保存（対象が存在する場合のみ）。"""
    src = Path(path)
    if not src.exists():
        return
    d = _hist_dir(path)
    d.mkdir(parents=True, exist_ok=True)
    snaps = _snaps(path)
    nxt = (int(snaps[-1].stem) + 1) if snaps else 0
    shutil.copyfile(src, d / f"{nxt:04d}.snap")
    # 古いものを間引く
    for old in _snaps(path)[:-MAX_DEPTH]:
        old.unlink()


def undo(path) -> bool:
    """最新スナップショットを復元。成功で True。"""
    snaps = _snaps(path)
    if not snaps:
        return False
    latest = snaps[-1]
    shutil.copyfile(latest, path)
    latest.unlink()
    return True


def depth(path) -> int:
    return len(_snaps(path))
