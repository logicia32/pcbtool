"""core.registry — 種別→ハンドラ の登録機構（プラグイン基盤）.

公開API: Registry
依存:     core.errors
不変条件: キーは一意。重複登録は RegistryError。これにより「機能追加=登録のみ／中心は不変」を保証する。

使い方:
    OBJECTS = Registry("objects")

    @OBJECTS.register("pad")
    class Pad: ...

    cls = OBJECTS.get("pad")
    for key, cls in OBJECTS.items(): ...
"""
from __future__ import annotations

from typing import Callable, Iterator, TypeVar

from .errors import RegistryError

__all__ = ["Registry"]

T = TypeVar("T")


class Registry:
    def __init__(self, name: str):
        self.name = name
        self._items: dict[str, object] = {}

    def register(self, key: str, value: T | None = None):
        """デコレータとしても直接呼び出しとしても使える登録。"""
        def _set(v: T) -> T:
            if key in self._items:
                raise RegistryError(f"[{self.name}] キー重複: {key!r}")
            self._items[key] = v
            return v
        if value is not None:        # 直接登録: reg.register("k", obj)
            return _set(value)
        return _set                  # デコレータ: @reg.register("k")

    def get(self, key: str):
        try:
            return self._items[key]
        except KeyError:
            raise RegistryError(f"[{self.name}] 未登録キー: {key!r}") from None

    def maybe(self, key: str):
        return self._items.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._items

    def items(self) -> Iterator[tuple[str, object]]:
        return iter(self._items.items())

    def keys(self):
        return self._items.keys()

    def values(self):
        return self._items.values()
