"""層間 import 方向の自動検証（依存は下向きのみ）。

ARCHITECTURE.md のルールをコードで強制する。違反があれば即失敗。
"""
import ast
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "pcbtool"

# 層の番号（小さいほど下位）。上位は下位にのみ依存してよい。
LAYER = {"core": 0, "schematic": 1, "pcb": 1, "library": 2, "mfg": 2,
         "flow": 3, "cli": 4, "web": 5, "gui": 6}
# 同一番号でも依存を許す例外（横方向の許可）
ALLOW = {("library", "schematic"), ("library", "pcb")}  # library は両ドメインに依存


def _subpkg(path: Path) -> str | None:
    rel = path.relative_to(PKG).parts
    return rel[0] if rel and rel[0] in LAYER else None


def _imported_subpkgs(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        mod = None
        if isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module
        elif isinstance(node, ast.Import):
            for n in node.names:
                if n.name.startswith("pcbtool."):
                    found.add(n.name.split(".")[1])
        if mod and "pcbtool" in mod:
            parts = mod.split("pcbtool.")[-1].split(".")
            if parts and parts[0] in LAYER:
                found.add(parts[0])
        # 相対 import (from ..pcb import ...) の解決
        if isinstance(node, ast.ImportFrom) and node.level and node.module:
            top = node.module.split(".")[0]
            if top in LAYER:
                found.add(top)
    return found


class TestLayering(unittest.TestCase):
    def test_no_upward_imports(self):
        violations = []
        for py in PKG.rglob("*.py"):
            here = _subpkg(py)
            if here is None:
                continue
            for dep in _imported_subpkgs(py):
                if dep == here:
                    continue
                if LAYER[dep] > LAYER[here] or (
                        LAYER[dep] == LAYER[here] and (here, dep) not in ALLOW):
                    violations.append(
                        f"{py.relative_to(PKG)} ({here}) → {dep} は依存方向違反")
        self.assertEqual(violations, [], "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
