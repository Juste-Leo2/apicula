"""Regression tests for GW2A-18C inter-bank HCLK bridges and PLL_L[0]/PLL_R[0].

Expected fuse coordinates are derived from Gowin IDE (gw_sh.exe) probes on
GW2A-LV18PG256C8/I7 and GW2AR-LV18QN88C8/I7.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from apycula import bitmatrix, bslib, chipdb, gowin_pack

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


def _run_packer(netlist_dict, args=None):
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        json_path = td_path / 'netlist.json'
        fs_path = td_path / 'out.fs'
        json_path.write_text(json.dumps(netlist_dict), encoding='utf-8')
        argv = ['gowin_pack', '-d', 'GW2A-18C', '-o', str(fs_path), *(args or []), str(json_path)]
        old_argv = sys.argv
        old_cwd = os.getcwd()
        try:
            sys.argv = argv
            os.chdir(str(td_path))
            gowin_pack.main()
        finally:
            sys.argv = old_argv
            os.chdir(old_cwd)
        return bslib.read_bitstream(str(fs_path))[0]


class GW2A18CHclkInterbankAndPllTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = chipdb.load_chipdb(str(ROOT / 'apycula' / 'GW2A-18C.msgpack.xz'))

    def test_chipdb_interbank_nodes_and_pips(self):
        # All 8 HCLK*_BANK_OUT* nodes connect their edge tile to center (27, 26).
        expected_edges = {
            'HCLK0_BANK_OUT0': (0, 27, 'HCLK_BANK_OUT0'),
            'HCLK0_BANK_OUT1': (0, 28, 'HCLK_BANK_OUT1'),
            'HCLK1_BANK_OUT0': (54, 27, 'HCLK_BANK_OUT0'),
            'HCLK1_BANK_OUT1': (54, 28, 'HCLK_BANK_OUT1'),
            'HCLK2_BANK_OUT0': (27, 0, 'HCLK_BANK_OUT0'),
            'HCLK2_BANK_OUT1': (27, 0, 'HCLK_BANK_OUT1'),
            'HCLK3_BANK_OUT0': (27, 55, 'HCLK_BANK_OUT0'),
            'HCLK3_BANK_OUT1': (27, 55, 'HCLK_BANK_OUT1'),
        }
        for node_name, edge_wire in expected_edges.items():
            _, wires = self.db.nodes[node_name]
            self.assertIn(edge_wire, wires, node_name)
            self.assertIn((27, 26, node_name), wires, node_name)

        # Both HCLKMUX0 and HCLKMUX1 in (27, 26) must reach all 4 edges and accept all 8 sources.
        _, mux0_wires = self.db.nodes['HCLKMUX0']
        _, mux1_wires = self.db.nodes['HCLKMUX1']
        self.assertIn((27, 26, 'HCLKMUX0'), mux0_wires)
        self.assertIn((27, 26, 'HCLKMUX1'), mux1_wires)

        center_cp = self.db[27, 26].clock_pips
        self.assertIn('HCLKMUX0', center_cp)
        self.assertIn('HCLKMUX1', center_cp)
        self.assertNotIn('LWSPINETL0', center_cp)
        self.assertEqual(set(center_cp['HCLKMUX0'].keys()), set(expected_edges.keys()))
        self.assertEqual(set(center_cp['HCLKMUX1'].keys()), set(expected_edges.keys()))
        self.assertEqual(center_cp['HCLKMUX0']['HCLK2_BANK_OUT0'], {(24, 30), (25, 30)})
        self.assertEqual(center_cp['HCLKMUX0']['HCLK3_BANK_OUT1'], set())
        self.assertEqual(center_cp['HCLKMUX1']['HCLK0_BANK_OUT1'], {(24, 48), (24, 49)})
        self.assertEqual(center_cp['HCLKMUX1']['HCLK1_BANK_OUT1'], {(24, 48), (25, 49)})
        self.assertEqual(center_cp['HCLKMUX1']['HCLK3_BANK_OUT1'], set())

        # Edge HCLK tiles must accept both IN0/IN1 -> BANK_OUT0 and IN2/IN3 -> BANK_OUT1.
        self.assertEqual(self.db.hclk_pips[(27, 0)]['HCLK_BANK_OUT0'], {'HCLK_IN0': set(), 'HCLK_IN1': {(12, 5)}})
        self.assertEqual(self.db.hclk_pips[(27, 0)]['HCLK_BANK_OUT1'], {'HCLK_IN2': set(), 'HCLK_IN3': {(12, 4)}})

    def test_chipdb_plls_enabled_on_gw2a18c(self):
        # GW2A-18C (PBGA256) supports PLL_L[0] (9, 0) and PLL_R[0] (9, 55); only GW2AR-18C disables them.
        for rc in ((9, 0), (9, 55)):
            disabled = self.db.extra_func.get(rc, {}).get('disabled', {})
            self.assertNotIn('PLL', disabled)
            self.assertEqual(disabled.get('PLL_devices'), ['GW2AR-18C'])

    def test_pack_all_interbank_hclk_fuses(self):
        expected = [
            (0, 27, 'HCLK_IN0', 'HCLK_BANK_OUT0', {(12, 6)}),
            (0, 27, 'HCLK_IN1', 'HCLK_BANK_OUT0', {(12, 5), (12, 6)}),
            (0, 27, 'HCLK_IN2', 'HCLK_BANK_OUT1', {(12, 3)}),
            (0, 27, 'HCLK_IN3', 'HCLK_BANK_OUT1', {(12, 3), (12, 4)}),
            (27, 0, 'HCLK_IN0', 'HCLK_BANK_OUT0', {(0, 16)}),
            (27, 0, 'HCLK_IN1', 'HCLK_BANK_OUT0', {(0, 16), (0, 18)}),
            (28, 0, 'HCLK_IN2', 'HCLK_BANK_OUT1', {(0, 41)}),
            (28, 0, 'HCLK_IN3', 'HCLK_BANK_OUT1', {(0, 41), (0, 42)}),
            (27, 54, 'HCLK_IN0', 'HCLK_BANK_OUT0', {(27, 16)}),
            (27, 54, 'HCLK_IN1', 'HCLK_BANK_OUT0', {(27, 16), (27, 18)}),
            (28, 54, 'HCLK_IN2', 'HCLK_BANK_OUT1', {(27, 41)}),
            (28, 54, 'HCLK_IN3', 'HCLK_BANK_OUT1', {(27, 41), (27, 42)}),
            (55, 27, 'HCLK_IN0', 'HCLK_BANK_OUT0', {(12, 61)}),
            (55, 27, 'HCLK_IN1', 'HCLK_BANK_OUT0', {(12, 61), (12, 62)}),
            (55, 27, 'HCLK_IN2', 'HCLK_BANK_OUT1', {(12, 64)}),
            (55, 27, 'HCLK_IN3', 'HCLK_BANK_OUT1', {(12, 63), (12, 64)}),
            (26, 27, 'HCLK2_BANK_OUT0', 'HCLKMUX0', {(24, 30), (25, 30)}),
            (26, 27, 'HCLK3_BANK_OUT1', 'HCLKMUX0', set()),
            (26, 27, 'HCLK0_BANK_OUT1', 'HCLKMUX1', {(24, 48), (24, 49)}),
            (26, 27, 'HCLK1_BANK_OUT1', 'HCLKMUX1', {(24, 48), (25, 49)}),
        ]
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / 'empty.json'
            json_path.write_text(json.dumps(_make_packer_netlist()), encoding='utf-8')
            old_argv = sys.argv
            try:
                sys.argv = ['gowin_pack', '-d', 'GW2A-18C', str(json_path)]
                cli = gowin_pack.CliArgs()
                dev = gowin_pack.GW2A_18C(cli, gowin_pack.Netlist(cli))
            finally:
                sys.argv = old_argv

        for x, y, src, dest, exp_bits in expected:
            fbs = dev.get_all_pips_fuses(iter([gowin_pack.PipDesc(x, y, src, dest)]))
            got = {b for fb in fbs for b in fb.bits}
            self.assertEqual(got, exp_bits, f'X{x}Y{y}/{src}->{dest}')

    def test_pack_pll_l0_via_hclk_bank_out0_end_to_end(self):
        # Packs rPLL at X0Y9/PLL (9, 0) driving Bottom HCLK through Left BRGMUX0 -> HCLKMUX0.
        routing = (
            'X0Y9/rPLLCLKOUTF4;;;'
            'X0Y27/HCLK_IN1;X0Y27/HCLK_IN1/TLPLL0CLK0;1;'
            'X0Y27/HCLK_BANK_OUT0;X0Y27/HCLK_BANK_OUT0/HCLK_IN1;1;'
            'X26Y27/HCLKMUX0;X26Y27/HCLKMUX0/HCLK2_BANK_OUT0;1;'
            'X27Y54/HCLK0_SECT0_IN;X27Y54/HCLK0_SECT0_IN/HCLK_BANK_IN0;1'
        )
        cells = {
            'u_pll': {
                'type': 'rPLL',
                'attributes': {'NEXTPNR_BEL': 'X0Y9/PLL'},
                'parameters': {
                    'FCLKIN': '27',
                    'IDIV_SEL': '10',
                    'FBDIV_SEL': '101011',
                    'ODIV_SEL': '10',
                    'DYN_SDIV_SEL': '10',
                    'CLKOUT_BYPASS': 'false',
                    'CLKOUTP_BYPASS': 'false',
                    'CLKOUTD_BYPASS': 'false',
                    'CLKOUTD_SRC': 'CLKOUT',
                    'CLKOUTD3_SRC': 'CLKOUT',
                    'CLKFB_SEL': 'internal',
                    'DYN_IDIV_SEL': 'false',
                    'DYN_FBDIV_SEL': 'false',
                    'DYN_ODIV_SEL': 'false',
                    'DYN_DA_EN': 'false',
                    'PSDA_SEL': '0000',
                    'DUTYDA_SEL': '1000',
                    'CLKOUT_FT_DIR': '1',
                    'CLKOUTP_FT_DIR': '1',
                    'CLKOUT_DLY_STEP': '0',
                    'CLKOUTP_DLY_STEP': '0',
                },
                'connections': {'CLKOUT': [2]},
            }
        }
        netnames = {'fclk': {'bits': [2], 'attributes': {'ROUTING': routing}}}
        fs_bitmap = _run_packer(_make_packer_netlist(cells=cells, netnames=netnames))
        bm = chipdb.tile_bitmap(self.db, fs_bitmap, empty=True)

        def ones(r, c):
            return {(int(rr), int(cc)) for rr, cc in zip(*bitmatrix.nonzero(bm[(r, c)]))}

        self.assertEqual(ones(27, 0) - set(self.db.const.get(self.db[27, 0].ttyp, [])),
                         {(11, 4), (11, 5), (11, 6), (12, 5), (12, 6)})
        self.assertEqual(ones(27, 26) - set(self.db.const.get(self.db[27, 26].ttyp, [])),
                         {(24, 30), (25, 30)})
        lw_idle_54_27 = {
            bit
            for srcs in self.db[54, 27].clock_pips.values()
            for src, bits in srcs.items()
            if src.startswith(('LWT', 'LWB'))
            for bit in bits
        }
        self.assertEqual(ones(54, 27) - set(self.db.const.get(self.db[54, 27].ttyp, [])) - lw_idle_54_27,
                         {(27, 34)})
        # Verify PLL fuses landed in (9, 1..3)
        self.assertGreater(len(ones(9, 2)), 0)
        self.assertGreater(len(ones(9, 3)), 0)


if __name__ == '__main__':
    unittest.main()
