# pcbtool — テキストから基板まで通す、Python 製 EDA ツール

Protel 99 SE を **手本（参考モデル）** にしつつ、ファイル互換は持たず、
独自のクリーンな JSON 形式で回路図・基板を扱う EDA ツール。
役割分担: **設計判断は人（やスクリプト）が持ち、幾何計算・検証・データ操作は Python が担う**。

設計はスケーラブル・スパゲティ防止を最優先。**層構造（依存は下向きのみ）** と
**レジストリ（機能追加＝登録のみ・中心は不変）** で構成。詳細は `ARCHITECTURE.md`。

## Circuit-as-Code — テキストから PCB まで一気通貫

外部 CAD への依存なしに、**Python テキストで回路を宣言 → 完成した PCB JSON が出る** フロー。
座標も配線経路も書かない。部品とネットを宣言するだけ。

```python
from pcbtool import dsl

c = dsl.Circuit("LM324_Amp")
u1 = c.add("U1", fp="DIP-14", value="LM324")
r1 = c.add("R1", fp="R0805", value="10k")
c1 = c.add("C1", fp="C0603", value="100nF")
j1 = c.add("J1", fp="HDR1x4", value="IO")

c.net("VCC", u1[4], c1[1], j1[1])
c.net("GND", u1[11], c1[2], j1[4])
c.net("VIN", j1[2], r1[1])
c.net("VOUT", u1[1], j1[3])

c.net_class("POWER", "VCC", "GND", width="20mil", clearance="12mil")

result = c.build(autoroute_board=True, drc=True,
                 save_to="amp.pcb.json", outline_mm=(80, 60))
print(f"配線 {result.routed}/{result.routed+result.remaining}  DRC {len(result.drc_issues)}")
# → python -m pcbtool.gui open amp.pcb.json で GUI 確認
```

ライブラリ ("DIP-14"/"R0805"/...) は **`std_library()` の 54 種（フットプリント）** が同梱（回路図シンボルは別途 `chips.py` の `ChipModel` などで持つ）。
書き換えたい場合は `c.build(library=自前のLibrary)`。`tools/make_footprints.py`
で自前ライブラリを生成できる（シルク・Pin1 マーカー・REF/型番テキスト付き）。

実例（どちらも LM324 アンプ回路の PCB を生成）:
- `examples/circuit_as_code.py` … テキスト宣言 → `build` の最小例。
- `examples/lm324_amp.py` … 素朴なおまかせ配置 → 手で配置調整 → rip-up の 3 段階（9/11 → 7/11 → 11/11）を並べて比較。

### 設計思想（Zenn 記事「Pythonで回路を書く」への回答）

| 観点 | 一般的な選択肢 | 本ツール |
|---|---|---|
| 外部依存 | skidl→KiCad、PySpice→ngspice 必須 | **純 Python + PySide6 のみ** |
| 中継ファイル | netlist → 配置 → 配線 を別ツールで | **1 メソッド (`Circuit.build`)** |
| スクリプト連携 | テキスト経由で可能 | **JSON は git diff 可、API は呼べる** |
| 単位 | 内部の浮動小数 | **整数 nm**（誤差なし） |

## モジュール構成 (v0.2)

```
pcbtool/
  core/       単位(nm)・幾何・registry・entity(translate/rotate)・errors（基盤、依存なし）
  schematic/  回路図: objects / sheet / netlist / erc / io
  pcb/        基板:   objects / layers / board / rules / drc / io
  library/    部品:   symbol / footprint / store / build（データシート起点の生成）
  mfg/        製造:   gerber(RS-274X) / drill(Excellon) / placement(P&P) / bom
  flow/       横断:   transfer（回路図→基板）
  cli/        UI:     framework / app / docio / history / commands/（drop-in 自動収集）
  gui/        UI:     PySide6 ネイティブ基板エディタ（scene / view / inspector / 各ダイアログ）
```

## デスクトップ GUI（基板エディタ・PySide6）

```bash
pip install PySide6                                       # 初回のみ
python -m pcbtool.gui open examples/divider.pcb.json      # ネイティブ窓で基板を開く
python -m pcbtool.gui snapshot div.pcb.json --out b.png   # 画面なしで PNG 出力（自己検証用）
```
**この 1 コマンドで基板エディタが立ち上がる。** エンジン
（`core`/`pcb`）は **in-process** で呼び、ファイル監視で **外部（CLI やスクリプト）の編集を自動リロード→再描画**
する（観察ループ：autoroute→保存→自動再描画）。配線は自動、人間は外形・部品配置・keepout・
取り付け穴・ルール・DRC を触る、という分担。

操作系は **Protel 99 SE に準拠**（ドットグリッド＋十字カーソル、座標ステータスバー）。主なキー:

| キー | 動作 | キー | 動作 |
|---|---|---|---|
| O | 基板外形編集モード | Space | 全体表示（Fit） |
| PgUp / PgDn | カーソル中心ズーム | Home | カーソルへパン |
| L | レイヤパネル開閉 | Q | 単位(mil/mm)切替 |
| F5 / End | 再読込 / 再描画 | Esc | 外形編集取消・ハイライト解除 |
| 右クリック | Find Similar Objects | Enter | 外形編集の確定 |

座標・寸法は **整数 nm**（変換は `core.units` のみ）。CLI 入出力は mil。

> 回路図・ライブラリの編集は現状 **CLI のみ**（`sch-*` / `lib-*`）。GUI は基板専用。

## 使い方（CLI）

```bash
# データシート → 部品ライブラリ生成（ピン表+パッケージ spec から lib を生成）
python -m pcbtool lib-build examples/ne555.part.json --out parts.lib.json  # spec → lib
python -m pcbtool lib-show  parts.lib.json                          # 生成物を確認

# 回路図を組む（部品はライブラリのシンボルから配置）
python -m pcbtool sch-new   div.schem.json --name "Divider"
python -m pcbtool sch-add   div.schem.json --designator R1 --symbol RES --comment 10k --at 1000,3000
python -m pcbtool sch-add   div.schem.json --designator R2 --symbol RES --comment 10k --at 2000,3000
python -m pcbtool sch-wire  div.schem.json --points 1400,3000 1900,3000
python -m pcbtool sch-power div.schem.json --net VCC --at 900,3000
python -m pcbtool sch-power div.schem.json --net GND --at 2400,3000
python -m pcbtool sch-label div.schem.json --text OUT --at 1400,3000

python -m pcbtool sch-info    div.schem.json
python -m pcbtool sch-netlist div.schem.json     # または --format json
python -m pcbtool sch-erc     div.schem.json

# 回路図 → 基板スケルトン生成 → DRC
python -m pcbtool transfer div.schem.json div.pcb.json --name "Divider PCB"
python -m pcbtool pcb-info  div.pcb.json
python -m pcbtool pcb-drc   div.pcb.json

# 基本編集（回路図/基板 共通。--designator か --index で対象指定）
python -m pcbtool move   div.schem.json --designator R1 --by 500,0
python -m pcbtool rotate div.schem.json --designator R2 --angle 90
python -m pcbtool copy   div.schem.json --designator R1 --as R3 --by 0,-500
python -m pcbtool delete div.schem.json --designator R2
python -m pcbtool undo   div.schem.json          # 直前の変更を取り消し

# 配線（手動 → ラッツネスト → 自動配線）
python -m pcbtool pcb-track div.pcb.json --start 0,0 --end 500,0 --width 10 --net OUT
python -m pcbtool pcb-via   div.pcb.json --at 500,0 --net OUT
python -m pcbtool ratsnest  div.pcb.json                   # 未配線接続を表示
python -m pcbtool autoroute div.pcb.json                   # グリッド迷路法で自動配線

# 製造出力
python -m pcbtool bom       div.schem.json                 # 部品表（--out で CSV）
python -m pcbtool pickplace div.pcb.json --out pp.csv      # 実装座標 CSV
python -m pcbtool drill     div.pcb.json --out board.drl   # Excellon NC ドリル
python -m pcbtool gerber    div.pcb.json --outdir gerber   # 層別 Gerber(RS-274X)
```

サンプル: `examples/divider.schem.json`, `examples/divider.pcb.json`。

## 拡張の仕方（スライディングウィンドウ開発）

- **新プリミティブ**: `schematic/objects.py` か `pcb/objects.py` にクラスを足し
  `@OBJECTS.register("kind")`。io は自動対応。
- **新ルール**: 関数を書いて `@ERC_RULES.register(...)` / `@DRC_RULES.register(...)`。
- **新コマンド**: `cli/commands/` にモジュールを置き `@command(...)`。app は自動収集。

いずれも中央ファイルの編集不要。1 モジュールだけを文脈に載せて作業できる。

## テスト

```bash
python -m unittest discover -s tests -p "test_*.py"
```
`tests/test_architecture.py` が層間 import 方向（依存は下向きのみ）を自動検証する。

## ロードマップ

1. ✅ 回路図コア（モデル/ネットリスト/ERC/IO/CLI）
2. ✅ 部品ライブラリ（再利用シンボル/フットプリント）
3. ✅ 基板コア（レイヤスタック/Pad/Track/Via/Arc/Fill/Polygon/ルール/DRC）
4. ✅ 回路図→基板の受け渡し（flow.transfer）
5. ✅ スケーラブルなモジュール設計（層構造 + レジストリ + 境界テスト）
6. ✅ 基本編集コマンド（move/rotate/copy/delete + Undo）
7. ✅ 製造出力（Gerber / NCドリル / Pick&Place / BOM）
8. ✅ 配線（手動 pcb-track/pcb-via → ラッツネスト → グリッド迷路法オートルート）
9. ✅ データシート→部品ライブラリ生成（library.build: ピン自動レイアウト + パッケージ生成器）
10. ✅ デスクトップ GUI：基板エディタ（PySide6、pan/zoom、ファイル監視ライブ同期、外形/配置/keepout/穴/ルール/DRC）
11. ⬜ 回路図の階層シート / アノテーション / バス展開
12. ⬜ オートルートの高度化（リップアップ&リトライ / 斜め配線 / 銅箔ベタ連動）

## いまの DRC でわかること（と、まだ見ないこと）

build 時と `pcb-drc` が検査するのは、次の範囲です。

- 最小線幅（`min_width`）
- 異ネットの **Track どうし** のクリアランス（`clearance`）
- 基板外形とのクリアランス（`edge_clearance`）
- ベタ（pour）と他ネット導体のクリアランス（`pour_clearance`）
- keepout 侵入（`keepout`）／最小ドリル径（`hole_size`）

まだ見ていません（今後の課題）:

- **Pad ↔ Track / Pad ↔ Pad** のクリアランス（現状の `clearance` は Track どうしのみ）
- アニュラリング（`ANNULAR_RING` はルールとしては定義済みですが DRC は未実装）

なので本ツールの「DRC 違反 0」は、**上記の範囲での 0** です。実基板に出す前は KiCad 等での確認をおすすめします。

## このツールの狙い（KiCad との違い）

エディタ単体なら KiCad で十分。本ツールの目的は **スクリプトと人が同じ JSON 設計データを
共同編集して基板レイアウトを時短する**こと。そのため全機能を「スクリプトから叩ける CLI/コア操作」
として実装し、デスクトップ GUI はその操作を**目視確認・微修正する視覚フロント**になる。
例: スクリプトが `transfer`→`autoroute` で基板を組む → 人が GUI で外形・配置・DRC を確認・修正、
という協調ループ。

## 参考

- `ARCHITECTURE.md` … モジュール設計と規約（必読）

## 小さな夢

まだまだ中途半端なツールですが、いつか **回路図と PCB レイアウトを、チャットで対話しながら完成できる** — そんな道具にしたくて、少しずつ育てています。
