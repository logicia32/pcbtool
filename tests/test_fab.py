"""Fab 出力 (Gerber + Drill + ソルダーレジスト + メタルマスク + ZIP) のテスト."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from pcbtool import dsl
from pcbtool.pcb import io
from pcbtool.mfg import export_fab, fab_zip, layer_gerber


class TestNewFootprints(unittest.TestCase):
    def test_ssop28_has_28_pads(self):
        lib = dsl.std_library()
        fp = lib.footprint("SSOP-28")
        self.assertEqual(len(fp.pads), 28)
        # 0.65mm ピッチ: 隣接 pin の Y 距離が 650000 nm
        pin1 = next(p for p in fp.pads if p.name == "1")
        pin2 = next(p for p in fp.pads if p.name == "2")
        self.assertAlmostEqual(abs(pin1.at[1] - pin2.at[1]), 650_000, delta=100)

    def test_dsub9_has_9_signal_pads_plus_fixings(self):
        lib = dsl.std_library()
        fp = lib.footprint("DSUB-9")
        sig = [p for p in fp.pads if p.name in {str(i) for i in range(1, 10)}]
        fix = [p for p in fp.pads if p.name in ("M1", "M2")]
        self.assertEqual(len(sig), 9)
        self.assertEqual(len(fix), 2)
        # 全 THT
        for p in fp.pads:
            self.assertGreater(p.hole, 0)
        # D 字シルクが含まれる (Arc が 1 つ以上)
        from pcbtool.pcb import Arc
        arcs = [s for s in fp.silk if isinstance(s, Arc)]
        self.assertGreater(len(arcs), 0)

    def test_usb_mini_b_has_5_signal_plus_shells(self):
        lib = dsl.std_library()
        fp = lib.footprint("USB-Mini-B")
        sig = [p for p in fp.pads if p.name in {"1", "2", "3", "4", "5"}]
        shell = [p for p in fp.pads if p.name.startswith("S")]
        self.assertEqual(len(sig), 5)
        self.assertEqual(len(shell), 4)

    def test_led_0805_has_polarity_silk(self):
        lib = dsl.std_library()
        fp = lib.footprint("LED-0805")
        self.assertEqual(len(fp.pads), 2)
        # 矩形シルク 4 本 + 極性マーカー 1 本 + REF + VAL の最小構成
        from pcbtool.pcb import Track
        tracks = [s for s in fp.silk if isinstance(s, Track)]
        self.assertGreaterEqual(len(tracks), 4)

    def test_mount_hole(self):
        lib = dsl.std_library()
        fp = lib.footprint("MOUNT-M3")
        self.assertEqual(len(fp.pads), 1)
        pad = fp.pads[0]
        self.assertGreater(pad.hole, 3_000_000)       # M3 ≈ 3.2mm


class TestMaskAndPasteGerber(unittest.TestCase):
    """ソルダーレジスト/メタルマスクが パッドから自動派生されるか。"""

    def _amp_board(self):
        c = dsl.Circuit("t")
        c.add("R1", fp="R0805", value="10k", at_mm=(10, 10))
        c.add("U1", fp="DIP-14", value="LM324", at_mm=(20, 10))
        return c.build(autoroute_board=False, drc=False).board

    def test_top_mask_has_smd_pads_bloated(self):
        b = self._amp_board()
        text = layer_gerber(b, "top_mask")
        # R0805 の SMD パッドが mask に出ている (D03 = flash)
        self.assertIn("D03*", text)
        # ヘッダに mm 単位
        self.assertIn("%MOMM*%", text)

    def test_bottom_mask_has_tht_pad_too(self):
        # DIP-14 (multi-layer THT) のパッドは top_mask にも bottom_mask にも出る
        b = self._amp_board()
        top = layer_gerber(b, "top_mask")
        bot = layer_gerber(b, "bottom_mask")
        # 両方に D03 がある
        self.assertIn("D03*", top)
        self.assertIn("D03*", bot)

    def test_top_paste_has_smd_only_not_tht(self):
        b = self._amp_board()
        text = layer_gerber(b, "top_paste")
        # R0805 は SMD → paste に出る
        self.assertIn("D03*", text)
        # DIP-14 (THT) は出ない: paste の D03 行数が SMD 数 (2 個) のみ
        d03_count = text.count("D03*")
        self.assertEqual(d03_count, 2, f"paste D03 = {d03_count} (期待 2 = R0805 のみ)")


class TestExportFab(unittest.TestCase):
    def test_export_produces_all_files(self):
        c = dsl.Circuit("fab_t")
        c.add("U1", fp="DIP-14", value="LM324", at_mm=(15, 15))
        c.add("R1", fp="R0805", value="10k",   at_mm=(25, 15))
        u1 = c.add("J1", fp="HDR1x4", value="J", at_mm=(35, 15))
        # 何か配線するため最低 1 ネット
        c.net("OUT", ("U1", "1"), ("R1", "1"))
        res = c.build(autoroute_board=False, drc=False)

        with tempfile.TemporaryDirectory() as tmp:
            files = export_fab(res.board, tmp, prefix="t")
        # 銅・mask・outline・drill は必ず生成
        self.assertIn("copper", files)
        self.assertIn("mask", files)
        self.assertIn("outline", files)
        self.assertIn("drill", files)
        self.assertIn("bom", files)
        self.assertIn("pnp", files)

    def test_fab_zip_contains_expected_extensions(self):
        c = dsl.Circuit("zip_t")
        c.add("U1", fp="DIP-14", value="LM324", at_mm=(15, 15))
        c.add("R1", fp="R0805", value="10k",   at_mm=(25, 15))
        res = c.build(autoroute_board=False, drc=False)
        with tempfile.TemporaryDirectory() as tmp:
            zp = Path(tmp) / "out.zip"
            fab_zip(res.board, zp, prefix="board")
            with zipfile.ZipFile(zp) as zf:
                names = set(zf.namelist())
        # GTL/GBL/GTS/GBS/GKO/TXT は必須
        for ext in (".GTL", ".GBL", ".GTS", ".GBS", ".GKO", ".TXT"):
            self.assertTrue(any(n.endswith(ext) for n in names),
                            f"{ext} が ZIP に無い: {names}")


class TestSilkInGerber(unittest.TestCase):
    """ComponentInst.silk が top_silk Gerber に展開されるか."""

    def test_component_silk_emitted_to_top_silk_gerber(self):
        c = dsl.Circuit("silk_t")
        # DIP-14 はシルク矩形+Pin1ドット+REF+VAL を持つ
        c.add("U1", fp="DIP-14", value="LM324", at_mm=(20, 20))
        res = c.build(autoroute_board=False, drc=False)
        text = layer_gerber(res.board, "top_silk")
        # 矩形シルクは Track 4 本 → D01 で複数本出る
        self.assertGreater(text.count("D01*"), 0,
                           "top_silk に component silk が反映されていない")

    def test_bottom_component_emits_bottom_silk(self):
        c = dsl.Circuit("silk_b")
        c.add("U1", fp="R0805", value="10k", at_mm=(20, 20), side="bottom")
        res = c.build(autoroute_board=False, drc=False)
        text = layer_gerber(res.board, "bottom_silk")
        self.assertGreater(text.count("D01*"), 0,
                           "bottom 配置で bottom_silk に出ない")


class TestNPTHSeparation(unittest.TestCase):
    """機構穴を NPTH として分離出力する."""

    def test_mount_hole_is_npth(self):
        c = dsl.Circuit("npth_t")
        c.add("H1", fp="MOUNT-M3", at_mm=(5, 5))
        res = c.build(autoroute_board=False, drc=False)
        # 取付穴は plated=False
        from pcbtool.mfg.drill import has_npth, _holes
        self.assertTrue(has_npth(res.board))
        self.assertEqual(len(_holes(res.board, plated=False)), 1)

    def test_dsub9_fixings_are_npth(self):
        c = dsl.Circuit("npth_d")
        c.add("J1", fp="DSUB-9", at_mm=(30, 25))
        res = c.build(autoroute_board=False, drc=False)
        from pcbtool.mfg.drill import has_npth, _holes
        # DSUB-9 の M1/M2 固定穴は NPTH
        self.assertTrue(has_npth(res.board))
        npth = _holes(res.board, plated=False)
        self.assertEqual(len(npth), 2)               # M1, M2

    def test_export_fab_produces_npth_file_when_needed(self):
        c = dsl.Circuit("npth_z")
        c.add("U1", fp="DIP-14", value="LM324", at_mm=(15, 15))
        c.add("H1", fp="MOUNT-M3", at_mm=(5, 5))
        res = c.build(autoroute_board=False, drc=False)
        with tempfile.TemporaryDirectory() as tmp:
            files = export_fab(res.board, tmp, prefix="t")
            self.assertIn("drill_npth", files,
                          f"NPTH 取付穴があるのに drill_npth が出ない: {files}")
            # PTH と NPTH の両方が出る
            self.assertIn("drill", files)


class TestFTDIExample(unittest.TestCase):
    """examples/ftdi_dsub.py 由来のボードを読んで Fab 出力できる回帰テスト。"""
    def test_load_and_fab(self):
        p = Path("examples/ftdi_dsub.pcb.json")
        if not p.exists():
            self.skipTest("ftdi_dsub.pcb.json が無い (まだ未生成)")
        b = io.load(p)
        self.assertGreaterEqual(len(b.components), 10)
        with tempfile.TemporaryDirectory() as tmp:
            zp = Path(tmp) / "ftdi.zip"
            fab_zip(b, zp, prefix="ftdi")
            self.assertTrue(zp.exists())
            with zipfile.ZipFile(zp) as zf:
                self.assertGreaterEqual(len(zf.namelist()), 7)


if __name__ == "__main__":
    unittest.main()
