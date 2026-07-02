"""cli.framework — コマンドレジストリと共通ヘルパ.

公開API: COMMANDS, Command, command, mil_xy, mil
依存:     core
不変条件: 各コマンドは @command(name, help) で run 関数を登録し、任意で configure 属性に
          引数定義関数を持つ。app.py は COMMANDS を走査してパーサを組む（中央 if/elif 無し）。
          CLI の座標入力は mil。内部単位(nm)へ変換して渡す。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..core import Registry, to_internal

__all__ = ["COMMANDS", "Command", "command", "mil_xy", "mil"]

COMMANDS = Registry("cli.commands")


@dataclass
class Command:
    name: str
    help: str
    run: Callable

    @property
    def configure(self) -> Callable | None:
        # run 関数に後付けした .configure を実行時に参照（登録順に依存しない）
        return getattr(self.run, "configure", None)


def command(name: str, help: str = ""):
    """コマンド登録デコレータ。run 関数に .configure 属性を付ければ引数定義に使われる。"""
    def deco(fn: Callable) -> Callable:
        COMMANDS.register(name, Command(name=name, help=help, run=fn))
        return fn
    return deco


def mil(v) -> int:
    return to_internal(float(v), "mil")


def mil_xy(s: str) -> tuple[int, int]:
    x, y = s.split(",")
    return (mil(x), mil(y))
