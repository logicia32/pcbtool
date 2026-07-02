"""pcbtool — Python 製 EDA ツール (独自実装)。

Protel 99 SE をデータモデルの手本にしつつ、互換は持たず独自のクリーンな
JSON 形式で回路図 / 基板を扱う。

層構造（依存は下向きのみ。詳細は ARCHITECTURE.md）:
    core      普遍基盤（units/geometry/registry/entity/errors）
    schematic 回路図ドメイン
    pcb       基板ドメイン
    library   部品/フットプリントライブラリ
    flow      ドメイン横断（回路図→基板）
    cli       コマンドラインUI

各サブパッケージの公開窓口はそれぞれの __init__ を参照。
"""

__version__ = "0.2.0"

from . import dsl

__all__ = ["__version__", "dsl"]
