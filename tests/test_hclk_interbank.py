import types
import unittest
from pathlib import Path

from apycula import chipdb, gowin_pack

ROOT = Path(__file__).resolve().parent.parent


def _make_packer(device: str) -> gowin_pack.Device:
    cls = getattr(gowin_pack, device.replace('-', '_'))
    cli_args = types.SimpleNamespace(get_device=lambda: device)
    return cls(cli_args, types.SimpleNamespace())


def _merge_bits(cell_bits: list[gowin_pack.CellFuseBits]) -> set[tuple[int, int]]:
    out = set()
    for cb in cell_bits:
        out.update(cb.bits)
    return out


class HclkInterbankTests(unittest.TestCase):
    # Expected fuses verified against IDE 1.9.10.03 (.fse files,
    # fusegenMem::setHclkAttr BRGMUX0_BRGOUT/BRGMUX1_BRGOUT, and gw_sh probes).

    def _load(self, device: str):
        path = ROOT / 'apycula' / f'{device}.msgpack.xz'
        if not path.exists():
            self.skipTest(f'{path.name} not built')
        return chipdb.load_chipdb(str(path))

    def test_cmux_bridge_wires_pre5a(self):
        cases = [
            ('GW1N-9C', (9, 26), False),
            ('GW2A-18', (27, 26), True),
            ('GW2A-18C', (27, 26), True),
        ]
        expected_srcs = {f'HCLK{i}_BANK_OUT{j}' for i in range(4) for j in range(2)}
        for device, center, is_gw2a in cases:
            with self.subTest(device=device):
                db = self._load(device)
                pips = db[center[0], center[1]].clock_pips
                self.assertIn('HCLKMUX0', pips)
                self.assertIn('HCLKMUX1', pips)
                self.assertTrue(expected_srcs.issubset(pips['HCLKMUX0'].keys()))
                self.assertTrue(expected_srcs.issubset(pips['HCLKMUX1'].keys()))
                self.assertEqual(pips['HCLKMUX0']['HCLK3_BANK_OUT1'], set())
                self.assertEqual(pips['HCLKMUX1']['HCLK3_BANK_OUT1'], set())
                self.assertFalse(any(k.startswith('LWSPINE') for k in pips))

                for src in expected_srcs:
                    self.assertIn((*center, src), db.nodes[src][1])
                for mux in ('HCLKMUX0', 'HCLKMUX1'):
                    self.assertIn((*center, mux), db.nodes[mux][1])

                if is_gw2a:
                    # GW2A.fse table 38 / gw_sh 1.9.10.03 bitstreams
                    self.assertEqual(pips['HCLKMUX0']['HCLK2_BANK_OUT0'], {(24, 30), (25, 30)})
                    self.assertEqual(pips['HCLKMUX1']['HCLK1_BANK_OUT0'], {(24, 48), (25, 49)})
                    self.assertEqual(pips['HCLKMUX0']['HCLK1_BANK_OUT1'], {(24, 31)})

    def test_peripheral_lwspine_preserved(self):
        cases = [
            ('GW1N-9C', 'LWSPINETL0'),
            ('GW2A-18', 'LWSPINEBL0'),
            ('GW2A-18C', 'LWSPINEBL0'),
        ]
        for device, left_wire in cases:
            with self.subTest(device=device):
                db = self._load(device)
                pips = db[0, 27].clock_pips
                self.assertIn(left_wire, pips)
                self.assertIn('LWSPINETR0', pips)
                self.assertEqual(db.wire_delay.get('LWSPINETL0'), 'X8')
                self.assertEqual(db.wire_delay.get('LWSPINETR0'), 'X8')
                self.assertIn('HCLK0_BANK_OUT0', db.wire_delay)

    def test_gw2a_edge_hclk_default_inputs(self):
        expected = {
            (0, 27): [('HCLK_BANK_OUT0', 'HCLK_IN0')],
            (0, 28): [('HCLK_BANK_OUT1', 'HCLK_IN2')],
            (54, 27): [('HCLK_BANK_OUT0', 'HCLK_IN0')],
            (54, 28): [('HCLK_BANK_OUT1', 'HCLK_IN2')],
            (27, 0): [('HCLK_BANK_OUT0', 'HCLK_IN0'), ('HCLK_BANK_OUT1', 'HCLK_IN2')],
            (27, 55): [('HCLK_BANK_OUT0', 'HCLK_IN0'), ('HCLK_BANK_OUT1', 'HCLK_IN2')],
        }
        for device in ('GW2A-18', 'GW2A-18C'):
            with self.subTest(device=device):
                db = self._load(device)
                for loc, pairs in expected.items():
                    for dest, src in pairs:
                        self.assertEqual(db.hclk_pips[loc][dest][src], set())
                        self.assertEqual(db.extra_func[loc]['hclk_pips'][dest][src], [])

    def test_gw2a_packer_brgmux_enable_fuses(self):
        # Coords in (col, row) matching ChipDB / gowin_pack convention.
        expected = [
            # Top edge: split across X27Y0 (OUT0) and X28Y0 (OUT1)
            ((27, 0), 'HCLK_IN0', 'HCLK_BANK_OUT0', {(0, 16)}),
            ((27, 0), 'HCLK_IN1', 'HCLK_BANK_OUT0', {(0, 16), (0, 18)}),
            ((28, 0), 'HCLK_IN2', 'HCLK_BANK_OUT1', {(0, 41)}),
            ((28, 0), 'HCLK_IN3', 'HCLK_BANK_OUT1', {(0, 41), (0, 42)}),
            # Bottom edge: split across X27Y54 (OUT0) and X28Y54 (OUT1)
            ((27, 54), 'HCLK_IN0', 'HCLK_BANK_OUT0', {(27, 16)}),
            ((27, 54), 'HCLK_IN1', 'HCLK_BANK_OUT0', {(27, 16), (27, 18)}),
            ((28, 54), 'HCLK_IN2', 'HCLK_BANK_OUT1', {(27, 41)}),
            ((28, 54), 'HCLK_IN3', 'HCLK_BANK_OUT1', {(27, 41), (27, 42)}),
            # Left edge: X0Y27
            ((0, 27), 'HCLK_IN0', 'HCLK_BANK_OUT0', {(12, 6)}),
            ((0, 27), 'HCLK_IN1', 'HCLK_BANK_OUT0', {(12, 5), (12, 6)}),
            ((0, 27), 'HCLK_IN2', 'HCLK_BANK_OUT1', {(12, 3)}),
            ((0, 27), 'HCLK_IN3', 'HCLK_BANK_OUT1', {(12, 3), (12, 4)}),
            # Right edge: X55Y27
            ((55, 27), 'HCLK_IN0', 'HCLK_BANK_OUT0', {(12, 61)}),
            ((55, 27), 'HCLK_IN1', 'HCLK_BANK_OUT0', {(12, 61), (12, 62)}),
            ((55, 27), 'HCLK_IN2', 'HCLK_BANK_OUT1', {(12, 64)}),
            ((55, 27), 'HCLK_IN3', 'HCLK_BANK_OUT1', {(12, 63), (12, 64)}),
        ]
        for device in ('GW2A-18', 'GW2A-18C'):
            self._load(device)
            packer = _make_packer(device)
            for (x, y), src, dest, bits in expected:
                with self.subTest(device=device, xy=(x, y), src=src, dest=dest):
                    fuses = _merge_bits(packer.get_all_hclk_pip_fuses(x, y, src, dest))
                    self.assertEqual(fuses, bits)
