"""cli.app — コマンド自動収集とパーサ生成.

公開API: build_parser, main
依存:     core, cli.framework, cli.commands(自動 import)
不変条件: cli/commands/ 配下の全モジュールを import して COMMANDS を満たし、
          登録順にサブパーサを生成する。コマンド追加は commands/ にファイルを足すだけ。
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil

from .framework import COMMANDS

__all__ = ["build_parser", "main"]


def _load_commands() -> None:
    from . import commands
    for info in pkgutil.iter_modules(commands.__path__):
        importlib.import_module(f"{commands.__name__}.{info.name}")


def build_parser() -> argparse.ArgumentParser:
    _load_commands()
    p = argparse.ArgumentParser(prog="pcbtool",
                                description="独自 EDA ツール（コア+CLI）")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, cmd in COMMANDS.items():
        sp = sub.add_parser(name, help=cmd.help)
        if cmd.configure:
            cmd.configure(sp)
        sp.set_defaults(_run=cmd.run)
    return p


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    args._run(args)
