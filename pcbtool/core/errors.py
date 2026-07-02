"""core.errors — pcbtool 共通の例外型.

公開API: PcbToolError, ValidationError, RegistryError, FormatError
依存:     （なし）
不変条件: すべての pcbtool 由来例外は PcbToolError を継承する。
"""
from __future__ import annotations

__all__ = ["PcbToolError", "ValidationError", "RegistryError", "FormatError"]


class PcbToolError(Exception):
    """pcbtool 由来の全例外の基底。"""


class ValidationError(PcbToolError):
    """モデルの不変条件違反。"""


class RegistryError(PcbToolError):
    """レジストリの未登録キー/重複登録など。"""


class FormatError(PcbToolError):
    """シリアライズ/デシリアライズの形式不一致。"""
