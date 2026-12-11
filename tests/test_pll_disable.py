import csv
import os
import unittest
from pathlib import Path

from apycula import chipdb

ROOT = Path(__file__).resolve().parent.parent


class Gw2aPllPackageDisableTests(unittest.TestCase):
    # IDE 1.9.10.03 device_info.csv and gw_sh (CT1130) disable row-9 PLLs
    # PLL_L[0] (9, 0) and PLL_R[0] (9, 55) only on 88-pin QFN packages.

    def _load(self, device: str):
        path = ROOT / 'apycula' / f'{device}.msgpack.xz'
        if not path.exists():
            self.skipTest(f'{path.name} not built')
        return chipdb.load_chipdb(str(path))

    def test_gw2a_pll_package_restrictions(self):
        for device in ('GW2A-18', 'GW2A-18C'):
            with self.subTest(device=device):
                db = self._load(device)
                for loc in ((9, 0), (9, 55)):
                    self.assertIn('RPLLA', db[loc[0], loc[1]].bels)
                    disabled = db.extra_func.get(loc, {}).get('disabled', {})
                    self.assertFalse(disabled.get('PLL'))
                    self.assertEqual(disabled.get('PLL_packages'), ['QFN88', 'QFN88P', 'QFN88PF'])
                for loc in ((45, 0), (45, 55)):
                    self.assertIn('RPLLA', db[loc[0], loc[1]].bels)
                    self.assertNotIn('disabled', db.extra_func.get(loc, {}))

    def test_pll_packages_match_device_info(self):
        gowinhome = os.environ.get('GOWINHOME')
        if not gowinhome:
            self.skipTest('GOWINHOME not set')
        csv_path = Path(gowinhome) / 'IDE/data/device/device_info.csv'
        by_variant = {}
        with open(csv_path, newline='') as f:
            for row in csv.reader(f):
                by_variant.setdefault(row[3], {})[row[6]] = int(row[18])

        for device, variants in (('GW2A-18', ('GW2A-18',)), ('GW2A-18C', ('GW2A-18C', 'GW2AR-18C'))):
            db = self._load(device)
            expected_two_pll_pkgs = sorted({
                pkg
                for var in variants
                for pkg, pll_count in by_variant[var].items()
                if pll_count == 2
            })
            actual_pkgs = sorted(
                set(db.extra_func[(9, 0)]['disabled']['PLL_packages'])
                & {pkg for pkg, _, _ in db.packages.values()}
            )
            self.assertEqual(actual_pkgs, expected_two_pll_pkgs)
            self.assertNotIn('PBGA256', db.extra_func[(9, 0)]['disabled']['PLL_packages'])


if __name__ == '__main__':
    unittest.main()
