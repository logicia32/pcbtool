"""pcbtool.gui — ネイティブ デスクトップ GUI (PySide6/Qt).

公開API: run（アプリ起動）, build_scene（Board→QGraphicsScene; テスト/スナップショット用）
依存:     pcb(io/board/objects/layers/routing/autoroute/drc), core, 外部: PySide6
不変条件: エンジン(core/pcb/...)は無改変。本層は最上位UIで、エンジンを in-process で呼ぶ。
          座標は内部単位(nm)のまま Qt シーンへ載せ、表示時に Y を反転(基板=上向き)する。
          描画は種別(KIND)→描画関数のディスパッチで行い if/elif の塊を作らない（拡張=関数追加）。
"""
from __future__ import annotations

from .scene import build_scene, RENDERERS

__all__ = ["build_scene", "RENDERERS", "run"]


def run(argv=None) -> int:
    """`python -m pcbtool.gui` のエントリ（遅延 import で Qt 依存を局所化）。"""
    from .app import run as _run
    return _run(argv)
