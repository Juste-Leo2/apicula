"""Regression tests for GW2A-18C Long Wire (LW / BUFS[0..7]) topology and packing.

Expected fuse polarities and hardware topology are verified against Gowin IDE
1.9.11.03 probes on GW2A-18C (PBGA256 / Tang Primer 20K).
"""

import json
import unittest
from pathlib import Path

from apycula import bitmatrix, bslib, chipdb, gowin_pack, gowin_unpack

ROOT = Path(__file__).resolve().parent.parent


def _make_packer_netlist(cells=None, netnames=None):
    nets = {
        '$PACKER_GND': {'bits': [0], 'attributes': {'ROUTING': ''}},
        '$PACKER_VCC': {'bits': [1], 'attributes': {'ROUTING': ''}},
    }
    if netnames:
        nets.update(netnames)
    return {
        'modules': {
            'top': {
                'settings': {
                    'packer.chipdb': 'GW2A-18C',
                    'packer.partno': 'GW2A-LV18PG256C8/I7',
                },
                'ports': {},
                'cells': cells or {},
                'netnames': nets,
            }
        }
    }


def _pack_netlist(netlist_dict):
    import os
    import sys
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        json_path = td_path / 'netlist.json'
        fs_path = td_path / 'out.fs'
        json_path.write_text(json.dumps(netlist_dict), encoding='utf-8')
        old_argv = sys.argv
        old_cwd = os.getcwd()
        try:
            sys.argv = ['gowin_pack', '-d', 'GW2A-18C', '-o', str(fs_path), str(json_path)]
            os.chdir(str(td_path))
            gowin_pack.main()
        finally:
            sys.argv = old_argv
            os.chdir(old_cwd)
        return bslib.read_bitstream(str(fs_path))[0]


def _splitter_fuse_bits(db, row, col):
    bits = {}
    for dst, srcs in db[row, col].clock_pips.items():
        for src, coords in srcs.items():
            if src.startswith(('LWT', 'LWB')):
                bits[dst] = coords
    return bits


class GW2A18CLongWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = chipdb.load_chipdb(str(ROOT / 'apycula' / 'GW2A-18C.msgpack.xz'))

    def test_lw_clk2_entry_nodes_and_extra_func(self):
        expected_entries = {
            'UNK154': (18, 29),
            'UNK155': (27, 29),
            'UNK156': (18, 26),
            'UNK157': (27, 26),
            'UNK158': (36, 29),
            'UNK159': (36, 26),
            'UNK160': (45, 29),
            'UNK161': (45, 26),
            'UNK162': (0, 30),
            'UNK163': (25, 55),
            'UNK164': (25, 0),
            'UNK165': (0, 25),
            'UNK166': (54, 30),
            'UNK167': (32, 55),
            'UNK168': (54, 25),
            'UNK169': (32, 0),
        }
        center_tiles = ((27, 26), (27, 27), (27, 28), (27, 29))
        for unk_name, (r_in, c_in) in expected_entries.items():
            wt, wires = self.db.nodes[unk_name]
            self.assertEqual(wt, '')
            self.assertIn((r_in, c_in, 'CLK2'), wires, unk_name)
            for cy, cx in center_tiles:
                used_in_center = any(unk_name in srcs for srcs in self.db[cy, cx].clock_pips.values())
                if used_in_center:
                    self.assertIn((cy, cx, unk_name), wires, (unk_name, cy, cx))
                else:
                    self.assertNotIn((cy, cx, unk_name), wires, (unk_name, cy, cx))
            ef = self.db.extra_func.get((r_in, c_in), {})
            self.assertIn([unk_name, 'CLK2'], ef.get('lw_gates', []))
            # Must not masquerade as general BUFG / PCLK clock gate.
            self.assertNotIn('buf', ef)
            self.assertNotIn('clock_gates', ef)

    def test_lw_center_muxes_and_band_splitters_connectivity(self):
        for ch in range(8):
            mux_col = 26 if ch == 7 else 27
            lwt_wt, lwt_wires = self.db.nodes[f'LWT{ch}']
            self.assertEqual(lwt_wt, 'GLOBAL_CLK')
            self.assertEqual(lwt_wires, {(27, mux_col, f'LWT{ch}'), (0, 27, f'LWT{ch}'), (17, 27, f'LWT{ch}')})

            lwb_col = 29 if ch == 7 else 28
            lwb_wt, lwb_wires = self.db.nodes[f'LWB{ch}']
            self.assertEqual(lwb_wt, 'GLOBAL_CLK')
            self.assertEqual(lwb_wires, {(27, lwb_col, f'LWB{ch}'), (36, 27, f'LWB{ch}')})

            # Each mux accepts 2 PCLK* + 10 UNK15x sources.
            self.assertEqual(len(self.db[27, mux_col].clock_pips[f'LWT{ch}']), 12)
            self.assertEqual(len(self.db[27, lwb_col].clock_pips[f'LWB{ch}']), 12)
            self.assertEqual(
                set(self.db[27, mux_col].clock_pips[f'LWT{ch}'].keys()),
                set(self.db[27, lwb_col].clock_pips[f'LWB{ch}'].keys()),
            )

        # UNK169 cannot feed ch0..2 or ch7, only ch3..6.
        for ch in (0, 1, 2, 7):
            col = 26 if ch == 7 else 27
            self.assertNotIn('UNK169', self.db[27, col].clock_pips[f'LWT{ch}'])
        for ch in (3, 4, 5, 6):
            self.assertIn('UNK169', self.db[27, 27].clock_pips[f'LWT{ch}'])
            self.assertIn('UNK169', self.db[27, 28].clock_pips[f'LWB{ch}'])

    def test_lw_half_spines_and_all_336_vertical_branches(self):
        tap_start = [3, 2, 1, 0]
        # Verify col 27 is strictly in Left half-spines and col 28 is in Right half-spines.
        expected_bands = [
            (0, 0, lambda i: f'LWSPINETR{i}', lambda i: f'LWSPINEBL{i}'),
            (1, 18, lambda i: f'LWSPINEB1R{i}', lambda i: f'UNK{1049 + i}'),
            (2, 36, lambda i: f'UNK{1073 + i}', lambda i: f'UNK{1081 + i}'),
        ]
        y_splits = {0: 0, 1: 17, 2: 36}
        for band, y_tap, left_fn, right_fn in expected_bands:
            y_split = y_splits[band]
            for ch in range(8):
                ss = 'SS00' if ch < 4 else 'SS40'
                _, lw_left = self.db.nodes[f'LW_SPINE_B{band}_L{ch}']
                _, lw_right = self.db.nodes[f'LW_SPINE_B{band}_R{ch}']
                self.assertIn((y_split, 27, left_fn(ch)), lw_left)
                self.assertIn((y_split, 27, right_fn(ch)), lw_right)
                expected_left_cols = {(y_tap, x, ss) for x in range(0, 28) if tap_start[x % 4] == ch % 4}
                expected_right_cols = {(y_tap, x, ss) for x in range(28, 56) if tap_start[x % 4] == ch % 4}
                self.assertEqual(lw_left - {(y_split, 27, left_fn(ch))}, expected_left_cols)
                self.assertEqual(lw_right - {(y_split, 27, right_fn(ch))}, expected_right_cols)
                if ch in (0, 4):
                    self.assertIn((y_tap, 27, ss), lw_left)
                    self.assertNotIn((y_tap, 27, ss), lw_right)
                if ch in (3, 7):
                    self.assertIn((y_tap, 28, ss), lw_right)
                    self.assertNotIn((y_tap, 28, ss), lw_left)

        # Verify every (band, tap_x, ch) across all 3 * 8 * 14 = 336 branches has
        # either a segment entry or dedicated LW_LT_* / LW_LBO_* nodes (no missing tiles).
        total_branches = 0
        for row_idx, (t_row, b_row) in enumerate([(0, 18), (19, 36), (37, 54)]):
            top_row = max(t_row - 1, 0)
            top_wires = [('LT02', 'LT13'), ('LT00', 'LT10'), ('LT00', 'LT10')][row_idx]
            bot_wires = [('LT20', 'LT30'), ('LT20', 'LT30'), ('LT02', 'LT13')][row_idx]
            for s_col in range(56):
                base_idx = tap_start[s_col % 4]
                min_x = s_col - 1 if s_col > 3 else 0
                max_x = min(55, s_col + 2)
                if 55 - max_x == 1:
                    max_x = 55
                for half_i in (0, 1):
                    idx = base_idx + 4 * half_i
                    total_branches += 1
                    ss_w = 'SS00' if idx < 4 else 'SS40'
                    self.assertIn(ss_w, self.db[top_row, s_col].pips[top_wires[half_i]])
                    if (top_row, s_col, idx) in self.db.segments:
                        seg = self.db.segments[(top_row, s_col, idx)]
                        self.assertEqual((seg['min_x'], seg['max_x']), (min_x, max_x))
                        self.assertEqual((seg['min_y'], seg['max_y']), (t_row, b_row))
                    else:
                        lt_local = f'LT0{1 + half_i * 3}'
                        _, lt_wires = self.db.nodes[f'LW_LT_{top_row}_{s_col}_{idx}']
                        self.assertIn((top_row, s_col, top_wires[half_i]), lt_wires)
                        self.assertIn((b_row, s_col, bot_wires[half_i]), lt_wires)
                        for r in range(t_row, b_row + 1):
                            self.assertIn((r, s_col, lt_local), lt_wires)
                            _, lbo_wires = self.db.nodes[f'LW_LBO_{r}_{s_col}_{idx}']
                            expected_lbo = {(r, s_col, f'LBO{half_i}')} | {
                                (r, c, f'LB{idx}1') for c in range(min_x, max_x + 1)
                            }
                            self.assertEqual(lbo_wires, expected_lbo)
        self.assertEqual(total_branches, 336)

    def test_spurious_wire2_lw_pips_stripped(self):
        for r, c in (
            (0, 27), (17, 27), (36, 27), (54, 27),
            (1, 9), (1, 45), (17, 9), (17, 45),
            (35, 9), (35, 45), (53, 9), (53, 45),
        ):
            pips = self.db[r, c].pips
            for dst, srcs in pips.items():
                self.assertFalse(dst.startswith('LWSPINE'), (r, c, dst))
                self.assertFalse(dst.startswith('UNK10') or dst.startswith('UNK11'), (r, c, dst))
                for src in srcs:
                    self.assertFalse(src.startswith('LWSPINE'), (r, c, dst, src))
                    self.assertFalse(src.startswith('UNK10') or src.startswith('UNK11'), (r, c, dst, src))

    def test_pack_empty_sets_all_64_splitter_bits_and_unpacks_clean(self):
        bm = _pack_netlist(_make_packer_netlist())
        tiles = chipdb.tile_bitmap(self.db, bm)
        gowin_unpack._device = 'GW2A-18C'
        for r, c in ((0, 27), (17, 27), (36, 27), (54, 27)):
            sbits = _splitter_fuse_bits(self.db, r, c)
            self.assertEqual(len(sbits), 16)
            for dst, coords in sbits.items():
                for fr, fc in coords:
                    self.assertEqual(tiles[r, c][fr][fc], 1, (r, c, dst, fr, fc))
            _, _, cp = gowin_unpack.parse_tile_(self.db, r, c, tiles[r, c])
            for dst in sbits:
                self.assertNotIn(dst, cp, (r, c, dst))

    def test_pack_single_band_right_clears_only_used_splitter_fuse(self):
        # Reproduce p_b0r topology: UNK162@(0,30) -> LWT0 -> (0,27) LWSPINEBL0 -> (0,43).LT02 <- SS00
        # -> (10,43).LBO0 <- LT01 -> (10,42).LSR0 <- LB01.
        routing = ';'.join([
            'X30Y0/CLK2', '', '1',
            'X27Y27/LWT0', 'X27Y27/LWT0/UNK162', '1',
            'X27Y0/LWSPINEBL0', 'X27Y0/LWSPINEBL0/LWT0', '1',
            'X43Y0/LT02', 'X43Y0/LT02/SS00', '1',
            'X43Y10/LBO0', 'X43Y10/LBO0/LT01', '1',
            'X42Y10/LSR0', 'X42Y10/LSR0/LB01', '1',
        ])
        nl = _make_packer_netlist(
            netnames={'lw_rst': {'bits': [2], 'attributes': {'ROUTING': routing}}}
        )
        bm = _pack_netlist(nl)
        tiles = chipdb.tile_bitmap(self.db, bm)

        # Center mux (27,27) LWT0 <- UNK162 bits [(24, 49), (25, 49)] must be 1.
        for fr, fc in self.db[27, 27].clock_pips['LWT0']['UNK162']:
            self.assertEqual(tiles[27, 27][fr][fc], 1)

        # (0,27) LWSPINEBL0 <- LWT0 must be 0 (active); the other 15 bits at (0,27) must be 1.
        s0 = _splitter_fuse_bits(self.db, 0, 27)
        for dst, coords in s0.items():
            expected = 0 if dst == 'LWSPINEBL0' else 1
            for fr, fc in coords:
                self.assertEqual(tiles[0, 27][fr][fc], expected, (dst, fr, fc))

        # (17,27), (36,27), (54,27) must stay all 1 (isolated).
        for r in (17, 36, 54):
            for dst, coords in _splitter_fuse_bits(self.db, r, 27).items():
                for fr, fc in coords:
                    self.assertEqual(tiles[r, 27][fr][fc], 1, (r, dst, fr, fc))

        # Tap, LBO, and local LSR0 fuses set; alonenode_6 on (0,43).LT02 stays 0.
        for fr, fc in self.db[0, 43].pips['LT02']['SS00']:
            self.assertEqual(tiles[0, 43][fr][fc], 1)
        for _, coords in self.db[0, 43].alonenode_6.get('LT02', []):
            for fr, fc in coords:
                self.assertEqual(tiles[0, 43][fr][fc], 0)
        for fr, fc in self.db[10, 43].pips['LBO0']['LT01']:
            self.assertEqual(tiles[10, 43][fr][fc], 1)
        for fr, fc in self.db[10, 42].pips['LSR0']['LB01']:
            self.assertEqual(tiles[10, 42][fr][fc], 1)

        # Unpack decodes ONLY LWSPINEBL0 -> LWT0 on (0,27).
        gowin_unpack._device = 'GW2A-18C'
        _, _, cp = gowin_unpack.parse_tile_(self.db, 0, 27, tiles[0, 27])
        self.assertEqual(cp.get('LWSPINEBL0'), 'LWT0')
        for dst in s0:
            if dst != 'LWSPINEBL0':
                self.assertNotIn(dst, cp)

    def test_pack_col27_belongs_to_left_half_spines(self):
        # ch0 feeding col 27 across band 1 & band 2 must open ONLY LWSPINEB1R0 and UNK1073.
        routing = ';'.join([
            'X29Y36/CLK2', '', '1',
            'X27Y27/LWT0', 'X27Y27/LWT0/UNK158', '1',
            'X28Y27/LWB0', 'X28Y27/LWB0/UNK158', '1',
            'X27Y17/LWSPINEB1R0', 'X27Y17/LWSPINEB1R0/LWT0', '1',
            'X27Y18/LT00', 'X27Y18/LT00/SS00', '1',
            'X27Y20/LBO0', 'X27Y20/LBO0/LT01', '1',
            'X27Y20/LSR0', 'X27Y20/LSR0/LB01', '1',
            'X27Y36/UNK1073', 'X27Y36/UNK1073/LWB0', '1',
            'X27Y36/LT00', 'X27Y36/LT00/SS00', '1',
            'X27Y40/LBO0', 'X27Y40/LBO0/LT01', '1',
            'X27Y40/LSR0', 'X27Y40/LSR0/LB01', '1',
        ])
        nl = _make_packer_netlist(
            netnames={'lw_c27': {'bits': [2], 'attributes': {'ROUTING': routing}}}
        )
        bm = _pack_netlist(nl)
        tiles = chipdb.tile_bitmap(self.db, bm)

        s17 = _splitter_fuse_bits(self.db, 17, 27)
        for dst, coords in s17.items():
            expected = 0 if dst == 'LWSPINEB1R0' else 1
            for fr, fc in coords:
                self.assertEqual(tiles[17, 27][fr][fc], expected, (17, dst))

        s36 = _splitter_fuse_bits(self.db, 36, 27)
        for dst, coords in s36.items():
            expected = 0 if dst == 'UNK1073' else 1
            for fr, fc in coords:
                self.assertEqual(tiles[36, 27][fr][fc], expected, (36, dst))

    def test_pack_7channel_ddr3_oracle_matches_gowin_splitters_and_center(self):
        # Reproduce exact 7-channel LW active configuration from Gowin Ddr3TesterTop.fs:
        # ch0: UNK161 -> LWB0 (B2 L)
        # ch1: UNK159 -> LWB1 (B2 R)
        # ch2: UNK160 -> LWB2 (B2 L)
        # ch3: UNK158 -> LWB3 (B2 L)
        # ch4: UNK169 -> LWT4 (B1 L) + LWB4 (B2 L+R)
        # ch5: UNK157 -> LWT5 (B1 L) + LWB5 (B2 L+R)
        # ch7: UNK168 -> LWB7 (B2 R)
        def rt(*pips):
            parts = []
            for idx, (x, y, dst, src) in enumerate(pips):
                wire = f'X{x}Y{y}/{dst}'
                pip = f'X{x}Y{y}/{dst}/{src}' if src else ''
                parts.extend([wire, pip, '1'])
            return ';'.join(parts)

        netnames = {
            'n0': {'bits': [2], 'attributes': {'ROUTING': rt(
                (26, 45, 'CLK2', ''), (28, 27, 'LWB0', 'UNK161'),
                (27, 36, 'UNK1073', 'LWB0'), (23, 36, 'LT00', 'SS00'), (23, 54, 'LBO0', 'LT01'),
            )}},
            'n1': {'bits': [3], 'attributes': {'ROUTING': rt(
                (26, 36, 'CLK2', ''), (28, 27, 'LWB1', 'UNK159'),
                (27, 36, 'UNK1082', 'LWB1'), (34, 36, 'LT00', 'SS00'), (34, 54, 'LBO0', 'LT01'),
            )}},
            'n2': {'bits': [4], 'attributes': {'ROUTING': rt(
                (29, 45, 'CLK2', ''), (28, 27, 'LWB2', 'UNK160'),
                (27, 36, 'UNK1075', 'LWB2'), (17, 36, 'LT00', 'SS00'), (17, 54, 'LBO0', 'LT01'),
            )}},
            'n3': {'bits': [5], 'attributes': {'ROUTING': rt(
                (29, 36, 'CLK2', ''), (28, 27, 'LWB3', 'UNK158'),
                (27, 36, 'UNK1076', 'LWB3'), (12, 36, 'LT00', 'SS00'), (12, 54, 'LBO0', 'LT01'),
            )}},
            'n4': {'bits': [6], 'attributes': {'ROUTING': rt(
                (0, 32, 'CLK2', ''), (27, 27, 'LWT4', 'UNK169'), (28, 27, 'LWB4', 'UNK169'),
                (27, 17, 'LWSPINEB1R4', 'LWT4'), (3, 18, 'LT10', 'SS40'),
                (27, 36, 'UNK1077', 'LWB4'), (27, 36, 'UNK1085', 'LWB4'),
                (3, 36, 'LT10', 'SS40'), (35, 36, 'LT10', 'SS40'),
            )}},
            'n5': {'bits': [7], 'attributes': {'ROUTING': rt(
                (26, 27, 'CLK2', ''), (27, 27, 'LWT5', 'UNK157'), (28, 27, 'LWB5', 'UNK157'),
                (27, 17, 'LWSPINEB1R5', 'LWT5'), (2, 18, 'LT10', 'SS40'),
                (27, 36, 'UNK1078', 'LWB5'), (27, 36, 'UNK1086', 'LWB5'),
                (2, 36, 'LT10', 'SS40'), (50, 36, 'LT10', 'SS40'),
            )}},
            'n7': {'bits': [8], 'attributes': {'ROUTING': rt(
                (25, 54, 'CLK2', ''), (29, 27, 'LWB7', 'UNK168'),
                (27, 36, 'UNK1088', 'LWB7'), (40, 36, 'LT10', 'SS40'), (40, 54, 'LBO1', 'LT04'),
            )}},
        }
        bm = _pack_netlist(_make_packer_netlist(netnames=netnames))
        tiles = chipdb.tile_bitmap(self.db, bm)

        # (0,27) and (54,27): all 16 bits = 1
        for r in (0, 54):
            for fr, fc in set().union(*_splitter_fuse_bits(self.db, r, 27).values()):
                self.assertEqual(tiles[r, 27][fr][fc], 1, (r, fr, fc))

        # (17,27): only LWSPINEB1R4 and LWSPINEB1R5 cleared (0)
        b1_zeros = {'LWSPINEB1R4', 'LWSPINEB1R5'}
        for dst, coords in _splitter_fuse_bits(self.db, 17, 27).items():
            expected = 0 if dst in b1_zeros else 1
            for fr, fc in coords:
                self.assertEqual(tiles[17, 27][fr][fc], expected, (17, dst))

        # (36,27): exact 9 active outputs cleared (0), other 7 remain 1
        b2_zeros = {
            'UNK1073', 'UNK1082', 'UNK1075', 'UNK1076',
            'UNK1077', 'UNK1085', 'UNK1078', 'UNK1086', 'UNK1088',
        }
        for dst, coords in _splitter_fuse_bits(self.db, 36, 27).items():
            expected = 0 if dst in b2_zeros else 1
            for fr, fc in coords:
                self.assertEqual(tiles[36, 27][fr][fc], expected, (36, dst))


if __name__ == '__main__':
    unittest.main()
