"""gui.__main__ — 起動エントリ。

    python -m pcbtool.gui open examples/divider.pcb.json       # ネイティブ窓
    python -m pcbtool.gui snapshot examples/divider.pcb.json --out board.png   # 画面なしPNG
"""
from __future__ import annotations

import sys

from .app import run

if __name__ == "__main__":
    sys.exit(run())
