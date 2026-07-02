"""core — pcbtool の普遍基盤層（他に依存しない）。

units / geometry / registry / entity / errors を集約して公開する。
"""
from .errors import PcbToolError, ValidationError, RegistryError, FormatError
from .geometry import Point, pt, add, sub, rotate, transform, manhattan, BBox
from .registry import Registry
from .entity import Entity, encode, decode_point
from .units import (
    INTERNAL_PER_MIL, INTERNAL_PER_MM,
    to_internal, from_internal, parse_length, format_length,
)

__all__ = [
    "PcbToolError", "ValidationError", "RegistryError", "FormatError",
    "Point", "pt", "add", "sub", "rotate", "transform", "manhattan", "BBox",
    "Registry", "Entity", "encode", "decode_point",
    "INTERNAL_PER_MIL", "INTERNAL_PER_MM",
    "to_internal", "from_internal", "parse_length", "format_length",
]
