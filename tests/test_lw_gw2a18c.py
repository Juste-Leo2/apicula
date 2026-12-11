"""Regression tests for GW2A-18C Long Wire (LW / BUFS[0..7]) chipdb topology.

Wire tables, CmuxIns entries, and center/splitter pip structures were verified
against Gowin IDE 1.9.10.03 data on GW2A-18C.
"""

import unittest
from pathlib import Path

from apycula import chipdb

ROOT = Path(__file__).resolve().parent.parent


class GW2A18CLongWireTopologyTests(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
