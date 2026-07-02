"""pcb.strategies — レース用ルーティング戦略の drop-in 収集。

このパッケージに置いた *.py（先頭 _ を除く）は import 時に自動で読み込まれ、
各モジュール内の `@router(...)` 登録が ROUTERS に入る。新アルゴリズム追加＝
ファイルを足すだけ（中央の編集不要）。cli/commands と同じ drop-in パターン。
"""
from __future__ import annotations

import importlib
import pkgutil

__all__: list[str] = []


def _load_all() -> None:
    for mod in pkgutil.iter_modules(__path__):
        if mod.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{mod.name}")


_load_all()
