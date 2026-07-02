# pcbtool アーキテクチャ

目的: **スライディングウィンドウ開発**（一度に1モジュールだけを文脈に載せて読み書きできる）と
**スパゲティ化の防止**を両立する、スケーラブルなモジュール設計。

## 設計原則（不変のルール）

1. **厳格な層構造 / 依存は下向きのみ。** 上の層は下の層に依存してよいが、逆・横は禁止。
   `tests/test_architecture.py` が import を走査して違反を自動検出する。
2. **1モジュール=1責務。** 各 `.py` は先頭に「契約ヘッダ」(役割・公開API・依存)を持ち、`__all__` を定義。
3. **拡張はファイル追加で行う（中心を編集しない）。** 増えるもの——オブジェクト種別・ERC/DRCルール・
   CLIコマンド・エクスポータ——はすべて **レジストリ**に自己登録する。`if/elif` の塊を作らない。
4. **ドメインは疎結合。** `schematic` と `pcb` は互いを知らない。橋渡しは `flow` 層だけが行う。
5. **座標は整数。** 単位・座標は `core` に集約し、各ドメインは生の浮動小数を持たない。

## 層とパッケージ

```
Layer 0  pcbtool/core/        他に依存しない普遍基盤
            units.py      mil/mm/nm の正規化と変換
            geometry.py   Point/回転/ミラー/距離/BBox
            registry.py   種別→ハンドラ登録（プラグイン基盤）
            entity.py     全永続オブジェクトの基底(Entity: kind/to_dict/from_dict)
            errors.py     例外型

Layer 1  pcbtool/schematic/   回路図ドメイン（core にのみ依存）
            objects.py    Component/Pin/Wire/Bus/NetLabel/PowerPort/Port（各々 registry 登録）
            sheet.py      Schematic ルート + Sheet
            netlist.py    幾何→ネット導出（Union-Find）
            erc.py        電気ルールチェック（ルールは registry 登録）
            io.py         JSON I/O（kind で codec をディスパッチ）

         pcbtool/pcb/         基板ドメイン（core にのみ依存）
            objects.py    Pad/Track/Via/Arc/Fill/Polygon/ComponentInst/Text（registry 登録）
            layers.py     LayerStack / Layer 定義
            board.py      Board ルート
            rules.py      デザインルール（Clearance/Width/...）
            drc.py        DRC（ルールは registry 登録）
            io.py         JSON I/O

         pcbtool/library/     部品/フットプリントライブラリ（core + schematic + pcb に依存）
            symbol.py     回路図シンボル定義（再利用可能なピン配置）
            footprint.py  PCB フットプリント定義
            store.py      JSON ライブラリの読込/検索/インスタンス化

         pcbtool/mfg/         製造出力（core + pcb + schematic に依存）
            gerber.py     Board → Gerber(RS-274X) 層別
            drill.py      Board → Excellon NC ドリル
            placement.py  Board → Pick&Place (CSV)
            bom.py        Schematic → 部品表 (CSV/表)

Layer 3  pcbtool/flow/        ドメイン横断（schematic + pcb + library に依存）
            transfer.py   回路図→基板（ネットリスト + フットプリント割付）

Layer 4  pcbtool/cli/         UI（全層に依存）
            framework.py  COMMANDS レジストリ + @command + mil入力ヘルパ
            app.py        commands/ を自動 import しパーサ生成（中央 if/elif 無し）
            docio.py      format タグで回路図/基板を自動判別ロード（編集コマンド用）
            history.py    Undo 用スナップショット（ステートレス CLI のため履歴をファイル保持）
            commands/     コマンド実装（ドメイン毎 1 ファイル、drop-in で自動収集）
```

### 単位の不変条件（重要）
内部・JSON とも座標/寸法は **整数のナノメートル(nm)**。変換は `core.units` のみが持つ
（1 mil = 25400 nm, 1 mm = 1e6 nm）。CLI 入出力は mil。回転は 0/90/180/270 のみ（整数厳密）。
これにより接続判定・DRC が浮動小数誤差で壊れない。

公開窓口は各パッケージの `__init__.py`（`__all__`）のみ。内部実装ファイルへ外から import しない。

## レジストリ（拡張の中心）

```python
OBJECTS   = Registry("objects")    # kind -> Entity サブクラス（schematic/pcb 各々が持つ）
ERC_RULES = Registry("erc")        # name -> 関数(Schematic)->[Issue]
DRC_RULES = Registry("drc")        # name -> 関数(Board)->[Issue]
COMMANDS  = Registry("commands")   # name -> CLI コマンド定義
```

- 新プリミティブ追加 = `objects.py` にクラスを足し `@OBJECTS.register("kind")` するだけ。io は自動対応。
- 新ルール追加 = 関数を書いて `@ERC_RULES.register("...")`。検証ループは触らない。
- 新コマンド追加 = `cli/commands/` にファイルを置き `@COMMANDS.register("...")`。

## スライディングウィンドウでの作業手順

ある機能をいじるとき、文脈に載せるのは原則 **3点だけ**:
1. `ARCHITECTURE.md`（この文書・規約）
2. 対象モジュール 1 ファイル
3. それが依存する下位層の **契約ヘッダ**（実装本体は不要なことが多い）

層を跨ぐ変更が必要になったら、それは設計の綻び。インターフェース（Entity/registry/単位）側を直す。

## 契約ヘッダのテンプレート

各モジュール先頭に置く:
```python
"""<モジュール名> — <一言の責務>.

公開API: <クラス/関数名...>
依存:     <core.xxx, ...>（下位層のみ）
不変条件: <このモジュールが守る前提>
"""
```
