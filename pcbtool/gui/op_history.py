"""先送り#2: 軽量操作履歴 (history.jsonl).

ネイティブ GUI で人間が行う構造変更 (配置 / 削除 / 移動 / 反転 / 層変更 /
外形編集など) を 1 行 1 JSON で追記する append-only ログ。正式な undo/redo
ではなく、「直前に GUI で何をしたか」を人間が後から追える監査ログ。

- 保存先: board ファイルと同じディレクトリの ``<base>.history.jsonl``
  (例 ``divider.pcb.json`` → ``divider.history.jsonl``)。
- 各行: ``{"ts": ISO8601, "op": str, ...fields}``。
- Qt 非依存。clock を注入できるのでテストで決定論的に検証できる。

`pcbtool/gui/editors/polygon.py` と同じく「ロジックは Qt から切り離して
unit test を最大化」の方針 に従う。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

# board ファイルの二段拡張子。長い順に試して取り除き、純粋な base 名を得る。
_BOARD_SUFFIXES = (".pcb.json", ".schem.json", ".json")


def history_path_for(board_path: str) -> str:
    """board ファイルパスから対応する history.jsonl パスを導出する。"""
    p = Path(board_path)
    name = p.name
    for suffix in _BOARD_SUFFIXES:
        if name.endswith(suffix):
            base = name[: -len(suffix)]
            break
    else:
        base = p.stem
    return str(p.with_name(f"{base}.history.jsonl"))


class OpHistory:
    """操作を 1 行 JSON で history.jsonl に追記するロガー。

    Parameters
    ----------
    board_path:
        現在開いている board ファイルのパス。書き込み先はここから導出する。
    clock:
        ``datetime`` を返す callable (テスト用)。既定は ``datetime.now``。
    enabled:
        False なら record は no-op (ログ無効化)。
    max_bytes:
        この byte 数を超えたら 1 世代だけ ``<path>.1`` へ退避し本体をリセット
        (無制限肥大の防止)。0 / None でローテーション無効。既定 1MB
        (≈ 1 行 100B として約 1 万操作分。退避と合わせて直近 ~2 万操作を保持)。
    """

    DEFAULT_MAX_BYTES = 1_000_000

    def __init__(self, board_path: str, *, clock=None, enabled: bool = True,
                 max_bytes: int | None = DEFAULT_MAX_BYTES):
        self.path = history_path_for(board_path)
        self._clock = clock or datetime.now
        self.enabled = enabled
        self.max_bytes = max_bytes

    def record(self, op: str, **fields) -> bool:
        """1 操作を追記する。書き込めたら True。

        履歴は補助的なログなので、その失敗が本処理 (board の保存・編集) を
        巻き込んではならない。IO 失敗・JSON 化不能なフィールド・clock 異常など
        いかなる例外も握りつぶして False を返す。
        """
        if not self.enabled:
            return False
        try:
            # 先に行を作る。フィールドが JSON 化不能ならここで失敗し、
            # ローテーション (本体退避) を起こさずに済む。
            entry = {"ts": self._clock().isoformat(timespec="seconds"), "op": op}
            entry.update(fields)
            line = json.dumps(entry, ensure_ascii=False)
            # 退避は append の直前。これで record 成功後は本体に最低 1 行が残り、
            # 「直前の操作」を常に本体から読める。
            self._rotate_if_needed()
            # newline="\n" で OS 既定の改行変換を抑止 (jsonl の移植性)。
            with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
        except Exception:
            return False
        return True

    def _rotate_if_needed(self) -> None:
        """サイズ上限超過なら本体を ``<path>.1`` に退避 (1 世代のみ)。

        os.replace は同一ファイルシステム上でアトミックに上書きするので、
        直近 1 世代のバックアップを保ちつつ本体を空に戻せる。失敗は無視。
        """
        if not self.max_bytes:
            return
        try:
            if os.path.getsize(self.path) > self.max_bytes:
                os.replace(self.path, self.path + ".1")
        except OSError:
            pass
