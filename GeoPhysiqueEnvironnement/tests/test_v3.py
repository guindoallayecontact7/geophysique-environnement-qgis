# -*- coding: utf-8 -*-
"""Tests hors ligne de la version 3 : catalogue anglais et bassin en un clic."""
import ast
import glob
import json
import os
import re
import string
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(PKG))

from GeoPhysiqueEnvironnement.acquisition import http as H  # noqa: E402
from GeoPhysiqueEnvironnement.analyses import watershed as W  # noqa: E402
from GeoPhysiqueEnvironnement.analyses.common import Context  # noqa: E402
from GeoPhysiqueEnvironnement.core import grid as G, hydrology as hy  # noqa: E402

FILL = {"fill": "fill", "max_depth": None}


def fields(text):
    return sorted((f[1], f[2] or "") for f in string.Formatter().parse(text) if f[1] is not None)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(PKG, "i18n_en.json"), encoding="utf-8") as f:
            self.cat = json.load(f)

    def test_placeholders(self):
        for fr, en in self.cat.items():
            self.assertEqual(fields(fr), fields(en), fr)

    def test_every_wrapped_text_is_translated(self):
        missing = []
        for path in glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True):
            if os.sep + "tests" + os.sep in path:
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_t" and n.args \
                        and isinstance(n.args[0], ast.Constant) and n.args[0].value not in self.cat:
                    missing.append(n.args[0].value)
        self.assertEqual(missing, [])

    def test_no_french_text_outside_the_catalog(self):
        """Tout texte français visible passe par _t(...) ou figure dans le catalogue."""
        french = re.compile(r"[éèêàùçîôÉÀ«»]|\b(les|des|une|pour|avec|dans|aucune?|ajoutez)\b", re.I)
        bilingual = ("The language will change",)
        left = []
        for path in glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True):
            if os.sep + "tests" + os.sep in path:
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            skip = {id(a) for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_t"
                    for a in n.args}
            skip |= {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
            left += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and id(n) not in skip and " " in n.value.strip() and french.search(n.value)
                     and n.value not in self.cat and not any(b in n.value for b in bilingual)]
        self.assertEqual(left, [])

    def test_english_has_no_french_accents(self):
        names = ("Köthe", "à")
        for fr, en in self.cat.items():
            text = en
            for n in names[:1]:
                text = text.replace(n, "")
            self.assertIsNone(re.search(r"[éèêàçùôîÉÈÀ«»]", text), en)


def valley(bounds, res, folder):
    """Vallée synthétique : pente vers le sud, versants vers l'axe x = 500200 (décalé pour un fond unique), crêtes à ± 40 km."""
    x0, y0, x1, y1 = bounds
    nc, nr = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    x = x0 + (np.arange(nc) + 0.5) * res
    y = y1 - (np.arange(nr) + 0.5) * res
    dx = np.abs(x - 500200.0)
    ridge_n = 1460000.0
    side = np.where(dx <= 40000.0, dx, 80000.0 - dx) * 0.01
    along = np.where(y <= ridge_n, y - 1300000.0, 2 * ridge_n - 1300000.0 - y) * 0.002
    z = side[None, :] + along[:, None] + 200.0
    srs = W.osr.SpatialReference()
    srs.ImportFromEPSG(32629)
    g = G.DemGrid(z, (x0, res, 0, y1, 0, -res), srs.ExportToWkt())
    return G.write_raster(os.path.join(folder, "v_{:.0f}_{:.0f}_{:.0f}.tif".format(res, x0, y1)), z, g)


class OneClickTests(unittest.TestCase):
    def test_grow_only_touched_sides(self):
        half, grown = W.grow({"w": 10.0, "s": 10.0, "e": 10.0, "n": 10.0}, ["n"], 2.0, 15.0)
        self.assertEqual(half, {"w": 10.0, "s": 10.0, "e": 10.0, "n": 15.0})
        self.assertTrue(grown)
        self.assertFalse(W.grow(half, ["n"], 2.0, 15.0)[1])

    def test_touched_sides(self):
        m = np.zeros((4, 5), bool)
        m[0, 2] = m[2, 4] = True
        self.assertEqual(W.touched_sides(m), ["e", "n"])

    def test_utm_limits(self):
        self.assertEqual(W.to_utm(-8.2, 13.3)[0], 32629)
        with self.assertRaises(ValueError):
            W.to_utm(0, 88)

    def test_window_grows_until_basin_is_whole(self):
        """Le bassin (80 km × 60 km au nord du point) dépasse la première fenêtre de 60 km."""
        calls = []
        old = W.COARSE_M, W.FINE_M
        W.COARSE_M, W.FINE_M = 500.0, 250.0
        try:
            with tempfile.TemporaryDirectory() as d:
                def fetch(src, bounds, epsg, res, folder, fb):
                    calls.append((src, tuple(bounds)))
                    return valley(bounds, res, d)
                ctx = Context(d)
                path, complete = W.locate(ctx, 500000.0, 1400000.0, 32629, 800.0, d, FILL, G.Feedback(), fetch)
                grid, mask, _ = W.trace(ctx, path, 1, 500000.0, 1400000.0, 800.0, FILL, G.Feedback())
                area = mask.sum() * grid.cell_area / 1e6
        finally:
            W.COARSE_M, W.FINE_M = old
        self.assertTrue(complete)
        self.assertEqual(W.touched_sides(mask), [])
        self.assertGreater(len([c for c in calls if c[0] == "cop90"]), 1)
        self.assertEqual(calls[-1][0], "cop30")
        # versants inclinés : le bassin est un peu moins large que le rectangle théorique de 4 800 km²
        self.assertGreater(area, 3500)
        self.assertLess(area, 5000)

    def test_large_basin_uses_smaller_steps(self):
        """Doubler dépasserait la limite de cellules : la fenêtre grandit par pas plus petits."""
        old = W.COARSE_M, W.FINE_M, W.MAX_CELLS
        W.COARSE_M, W.FINE_M, W.MAX_CELLS = 500.0, 250.0, 50000
        try:
            with tempfile.TemporaryDirectory() as d:
                path, complete = W.locate(Context(d), 500000.0, 1400000.0, 32629, 800.0, d, FILL, G.Feedback(),
                                          lambda src, b, epsg, res, folder, fb: valley(b, res, d))
        finally:
            W.COARSE_M, W.FINE_M, W.MAX_CELLS = old
        self.assertTrue(complete)

    def test_coarse_result_kept_when_fine_dem_fails(self):
        old = W.COARSE_M, W.FINE_M
        W.COARSE_M, W.FINE_M = 500.0, 250.0
        try:
            with tempfile.TemporaryDirectory() as d:
                def fetch(src, bounds, epsg, res, folder, fb):
                    if src == "cop30":
                        raise RuntimeError("coupure")
                    return valley(bounds, res, d)
                path, complete = W.locate(Context(d), 500000.0, 1400000.0, 32629, 800.0, d, FILL, G.Feedback(), fetch)
        finally:
            W.COARSE_M, W.FINE_M = old
        self.assertTrue(complete)
        self.assertIn("v_500", path)


def merge_reference(model, seeds, outlet, min_cells):
    """Version directe : tout est recalculé après chaque fusion."""
    seeds = [int(s) for s in seeds]
    while True:
        lab = hy.label_basins(model, np.array(seeds))
        cnt = np.bincount(lab, minlength=len(seeds) + 1)[1:]
        cand = [(cnt[i], i) for i, s in enumerate(seeds) if s != outlet and cnt[i] < min_cells]
        if not cand:
            return np.array(seeds, np.int64), lab
        seeds.pop(min(cand)[1])


class MergeTests(unittest.TestCase):
    def test_same_result_as_direct_version(self):
        rng = np.random.default_rng(5)
        for k in range(12):
            z = rng.random((40, 50)).cumsum(0).cumsum(1) * 0.01 + rng.random((40, 50)) * 3
            ok = np.ones(z.shape, bool)
            filled, sinks, _ = hy.fill_depressions(z, ok, 30.0, 30.0, None, G.Feedback())
            model = hy.route_d8(filled, ok, 30.0, 30.0, sinks, G.Feedback())
            acc = hy.accumulate_d8(model)
            net = hy.extract_streams(model, acc, 8.0, G.Feedback())
            outlet = int(np.nanargmax(acc))
            mask = hy.label_basins(model, [outlet]) == 1
            seeds = hy.subbasin_seeds(model, net, mask, outlet, "liens")
            for limit in (5, 20, 60, 5000):
                a, la = hy.merge_small_subbasins(model, seeds, outlet, limit)
                b, lb = merge_reference(model, seeds, outlet, limit)
                np.testing.assert_array_equal(a, b)
                np.testing.assert_array_equal(la, lb)


class HttpTests(unittest.TestCase):
    def test_redact_signed_urls(self):
        for text in ("x https://a.blob.core.windows.net/c/f.tif?sig=ABC y", "Max retries (url: /c/f.tif?sig=ABC)",
                     "/vsicurl/https://dds.usgs.gov/download/ABC/f"):
            self.assertNotIn("ABC", H.redact(text))

    @unittest.skipIf(H.requests is None, "requests absent")
    def test_token_only_to_allowed_https_hosts(self):
        dom = ["earthdata.nasa.gov"]
        self.assertTrue(H._host_ok("https://data.earthdata.nasa.gov/x", dom))
        for url in ("http://data.earthdata.nasa.gov/x", "https://evil.example\\@data.earthdata.nasa.gov/x",
                    "https://earthdata.nasa.gov.evil.example/x"):
            self.assertFalse(H._host_ok(url, dom), url)


if __name__ == "__main__":
    unittest.main()
