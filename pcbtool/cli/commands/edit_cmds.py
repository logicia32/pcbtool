"""cli.commands.edit_cmds — 基本編集コマンド（回路図/基板 共通）.

公開: move / rotate / delete / copy / undo
依存: cli.docio, cli.history, cli.framework
不変条件: 対象は --designator（部品）または --index（top-level オブジェクト位置）で指定。
          変更前に history.record でスナップショットを取り、undo で巻き戻せる。
          幾何変換は Entity.translate / Entity.rotate（宣言的）に委譲する。
"""
from __future__ import annotations

import sys

from ...core import format_length
from .. import history
from ..docio import load_doc
from ..framework import command, mil_xy, mil


def _resolve(doc, args) -> list:
    """(index, obj) のリストを返す。"""
    if getattr(args, "designator", None):
        out = [(i, o) for i, o in enumerate(doc.objects)
               if getattr(o, "designator", None) == args.designator]
        if not out:
            sys.exit(f"見つかりません: designator={args.designator}")
        return out
    if getattr(args, "index", None) is not None:
        if not (0 <= args.index < len(doc.objects)):
            sys.exit(f"index 範囲外: {args.index} (0..{len(doc.objects)-1})")
        return [(args.index, doc.objects[args.index])]
    sys.exit("--designator か --index のいずれかを指定してください")


def _center(obj):
    if hasattr(obj, "at"):
        return obj.at
    pts = []
    for n in obj.GEOM_POINTS:
        pts.append(getattr(obj, n))
    for n in obj.GEOM_POINT_LISTS:
        pts += list(getattr(obj, n))
    if not pts:
        return (0, 0)
    return (sum(p[0] for p in pts) // len(pts), sum(p[1] for p in pts) // len(pts))


def _selector_args(p):
    p.add_argument("file")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--designator")
    g.add_argument("--index", type=int)


@command("move", "オブジェクトを平行移動")
def move(a):
    history.record(a.file)
    doc = load_doc(a.file)
    dx, dy = mil_xy(a.by)
    for _i, obj in _resolve(doc, a):
        obj.translate(dx, dy)
    doc.save()
    print(f"移動: {a.designator or f'#{a.index}'} by {a.by}mil")
move.configure = lambda p: (_selector_args(p),
                            p.add_argument("--by", required=True, help="dx,dy (mil)"))


@command("rotate", "オブジェクトを回転（部品は自身の原点まわり）")
def rotate(a):
    history.record(a.file)
    doc = load_doc(a.file)
    for _i, obj in _resolve(doc, a):
        center = mil_xy(a.about) if a.about else _center(obj)
        obj.rotate(a.angle, center)
    doc.save()
    print(f"回転: {a.designator or f'#{a.index}'} {a.angle}度")
rotate.configure = lambda p: (_selector_args(p),
                              p.add_argument("--angle", type=int, required=True,
                                             choices=[90, 180, 270]),
                              p.add_argument("--about", help="回転中心 x,y(mil)。"
                                             "省略時は対象の原点/重心"))


@command("delete", "オブジェクトを削除")
def delete(a):
    history.record(a.file)
    doc = load_doc(a.file)
    targets = {id(o) for _i, o in _resolve(doc, a)}
    doc.obj.objects = [o for o in doc.objects if id(o) not in targets]
    doc.save()
    print(f"削除: {a.designator or f'#{a.index}'}")
delete.configure = _selector_args


@command("copy", "オブジェクトを複製（部品は新 designator 必須）")
def copy(a):
    history.record(a.file)
    doc = load_doc(a.file)
    dx, dy = mil_xy(a.by) if a.by else (mil(100), mil(-100))
    made = 0
    for _i, obj in _resolve(doc, a):
        clone = type(obj).from_dict(obj.to_dict())
        clone.translate(dx, dy)
        if hasattr(clone, "designator"):
            if not a.as_:
                sys.exit("部品の複製には --as <新designator> が必要です")
            clone.designator = a.as_
        doc.obj.add(clone)
        made += 1
    doc.save()
    print(f"複製: {made}個 (offset {a.by or '100,-100'}mil)")
copy.configure = lambda p: (_selector_args(p),
                            p.add_argument("--by", help="複製先オフセット dx,dy(mil)"),
                            p.add_argument("--as", dest="as_",
                                           help="複製部品の新 designator"))


@command("undo", "直前の変更を取り消す")
def undo(a):
    if history.undo(a.file):
        print(f"取り消しました（残り履歴 {history.depth(a.file)} 件）")
    else:
        print("取り消せる履歴がありません")
undo.configure = lambda p: p.add_argument("file")
