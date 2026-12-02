import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from apycula import bslib, chipdb

ROOT = Path(__file__).resolve().parent.parent
CHIPDB = ROOT / 'apycula' / 'GW2A-18C.msgpack.xz'
_DB = None


def _get_db():
    global _DB
    if _DB is None:
        _DB = chipdb.load_chipdb(str(CHIPDB))
    return _DB


def pack_tile_fuses(cells, coord):
    """Pack a minimal GW2A-18C netlist with gowin_pack and return (proc, ones_at_coord)."""
    netlist = {
        'modules': {
            'top': {
                'settings': {'packer.chipdb': 'GW2A-18C'},
                'netnames': {
                    '$PACKER_GND': {'bits': [2], 'attributes': {'ROUTING': ''}},
                    '$PACKER_VCC': {'bits': [3], 'attributes': {'ROUTING': ''}},
                    'fclk': {'bits': [4], 'attributes': {'ROUTING': ''}},
                    'pclk': {'bits': [5], 'attributes': {'ROUTING': ''}},
                    'rst': {'bits': [6], 'attributes': {'ROUTING': ''}},
                },
                'cells': cells,
            }
        }
    }
    with tempfile.TemporaryDirectory() as tmp:
        pnr_path = os.path.join(tmp, 'pnr.json')
        fs_path = os.path.join(tmp, 'top.fs')
        with open(pnr_path, 'w') as f:
            json.dump(netlist, f)
        proc = subprocess.run(
            [sys.executable, '-m', 'apycula.gowin_pack', '-d', 'GW2A-18C', '-o', fs_path, pnr_path],
            cwd=tmp,
            capture_output=True,
            text=True,
            env={**os.environ, 'PYTHONPATH': str(ROOT)},
        )
        ones = set()
        if proc.returncode == 0:
            bm, _, _, _ = bslib.read_bitstream(fs_path)
            tiles = chipdb.tile_bitmap(_get_db(), bm, empty=True)
            t = tiles[coord]
            ones = {(r, c) for r in range(len(t)) for c in range(len(t[0])) if int(t[r][c]) == 1}
        return proc, ones


class GW2ADllDqsTests(unittest.TestCase):
    def test_dll_parameters_and_nextpnr_space_suffix(self):
        dll_mask = set().union(*_get_db().shortval[49]['DLL0'].values())
        base_bits = {(0, 67), (2, 67), (3, 67), (10, 67), (12, 67), (13, 67), (14, 67)}
        proc, ones = pack_tile_fuses({
            'u_dll': {
                'type': 'DLL',
                'attributes': {'NEXTPNR_BEL': 'X55Y54/DLL'},
                'parameters': {'SCAL_EN': 'true', 'CODESCAL': '101 '},
                'connections': {'CLKIN': [4], 'STOP': [2], 'UPDNCNTL': [2], 'RESET': [6], 'LOCK': [7]},
            }
        }, coord=(54, 55))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(ones & dll_mask, base_bits)

        proc2, ones2 = pack_tile_fuses({
            'u_dll': {
                'type': 'DLL',
                'attributes': {'NEXTPNR_BEL': 'X55Y54/DLL'},
                'parameters': {'SCAL_EN': 'false', 'CODESCAL': '010 ', 'DIV_SEL': '1 '},
                'connections': {'CLKIN': [4], 'STOP': [2], 'UPDNCNTL': [2], 'RESET': [6], 'LOCK': [7]},
            }
        }, coord=(54, 55))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(ones2 & dll_mask, {(1, 67), (5, 67), (10, 67), (12, 67), (13, 67), (14, 67)})

    def test_dqs_modes_far_half_hwl_gsr_and_no_reset(self):
        # DQS5 @(54,10) is far from BR DLL -> idx 7 (27,8) set
        proc5, ones5 = pack_tile_fuses({
            'u_dqs5': {
                'type': 'DQS',
                'attributes': {'NEXTPNR_BEL': 'X10Y54/DQS', 'DQS_NO_RESET': '1 '},
                'parameters': {'DQS_MODE': 'X4', 'HWL': 'false', 'GSREN': 'false'},
                'connections': {'FCLK': [4], 'PCLK': [5], 'RESET': [2]},
            }
        }, coord=(54, 10))
        self.assertEqual(proc5.returncode, 0, proc5.stderr)
        expected_base = {
            (27, 6), (27, 7), (27, 10), (27, 11), (27, 13), (27, 14), (27, 17), (27, 18), (27, 19)
        }
        self.assertEqual(ones5, expected_base | {(27, 8), (27, 12)})

        # DQS6 @(54,45) is near BR DLL -> no (27,8); HWL=true adds (27,42); GSREN=true drops (27,7); idx 19 (27,12) stays set
        proc6, ones6 = pack_tile_fuses({
            'u_dqs6': {
                'type': 'DQS',
                'attributes': {'NEXTPNR_BEL': 'X45Y54/DQS'},
                'parameters': {'DQS_MODE': 'X2', 'HWL': 'true', 'GSREN': 'true'},
                'connections': {'FCLK': [4], 'PCLK': [5], 'RESET': [6]},
            }
        }, coord=(54, 45))
        self.assertEqual(proc6.returncode, 0, proc6.stderr)
        self.assertEqual(ones6, {(27, 6), (27, 12), (27, 13), (27, 14), (27, 17), (27, 18), (27, 19), (27, 42)})

    def test_chipdb_contains_all_16_dqs_groups_and_hclk_fclk(self):
        db = _get_db()
        dqs_tiles = {
            info['dqs']['dqs_group']: (rc, info['dqs']['is_far'], db.hclk_pips.get(rc, {}).get('FCLK', {}))
            for rc, info in db.extra_func.items()
            if 'dqs' in info
        }
        self.assertEqual(set(dqs_tiles.keys()), set(range(16)))
        self.assertIn('HCLK_OUT0', dqs_tiles[5][2])
        self.assertIn('HCLK_OUT1', dqs_tiles[6][2])
        self.assertTrue(dqs_tiles[5][1])
        self.assertFalse(dqs_tiles[6][1])


if __name__ == '__main__':
    unittest.main()
