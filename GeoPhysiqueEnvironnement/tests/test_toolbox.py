# -*- coding: utf-8 -*-
"""Tests des outils Traitements dans QGIS, sur l'exemple de Wegnia (sans réseau).

Usage : python-qgis-ltr.bat tests/test_toolbox.py
"""
import os
import sys
import tempfile
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(PKG))

from qgis.core import (  # noqa: E402
    QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProcessingException,
    QgsProcessingFeedback, QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm,
    QgsProcessingModelChildParameterSource, QgsProcessingModelOutput, QgsProcessingModelParameter,
    QgsProcessingParameterRasterLayer, QgsProject, QgsRasterLayer, QgsVectorLayer,
)

QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", ""), True)
qgs = QgsApplication([], True)
qgs.initQgis()
sys.path.append(os.path.join(os.environ.get("QGIS_PREFIX_PATH", ""), "python", "plugins"))
import processing  # noqa: E402
from osgeo import gdal  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()

import GeoPhysiqueEnvironnement as pkg  # noqa: E402
from GeoPhysiqueEnvironnement.i18n import LANG  # noqa: E402

plugin = pkg.classFactory(None)
plugin.initProcessing()

DEM = os.path.join(PKG, "demo", "wegnia_copernicus_90m.tif")
OUTLET = "593325,1470885 [EPSG:32629]"
TMP = "TEMPORARY_OUTPUT"


def run(name, **params):
    return processing.run("tgs:" + name, params)


class ToolboxTests(unittest.TestCase):
    def test_provider(self):
        algs = {a.name(): a for a in QgsApplication.processingRegistry().providerById("tgs").algorithms()}
        self.assertEqual(len(algs), 8)
        for a in algs.values():
            self.assertTrue(a.displayName() and a.group() and a.shortHelpString(), a.name())

    def points(self, coords, crs="EPSG:32629"):
        lyr = QgsVectorLayer("Point?crs=" + crs, "p", "memory")
        feats = []
        for x, y in coords:
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
            feats.append(f)
        lyr.dataProvider().addFeatures(feats)
        return lyr

    def test_watersheds_from_outlets(self):
        r = run("watershedsfromoutlets", DEM=DEM, OUTLETS=self.points([(593325, 1470885)]), RADIUS=300, BASINS=TMP,
                STREAMS=TMP, SNAPPED=TMP)
        feats = list(r["BASINS"].getFeatures())
        self.assertEqual(len(feats), 1)
        self.assertAlmostEqual(feats[0]["aire_km2"], 1149.0, delta=1.0)
        self.assertAlmostEqual(feats[0].geometry().area() / 1e6, feats[0]["aire_km2"], delta=0.5)
        self.assertGreater(r["STREAMS"].featureCount(), 50)
        self.assertEqual(r["SNAPPED"].featureCount(), 1)
        self.assertEqual(r["BASINS"].crs().authid(), "EPSG:32629")

    def test_outlets_in_another_crs(self):
        r = run("watershedsfromoutlets", DEM=DEM, OUTLETS=self.points([(-8.13854, 13.30318)], "EPSG:4326"), RADIUS=600,
                BASINS=TMP)
        self.assertAlmostEqual(next(r["BASINS"].getFeatures())["aire_km2"], 1149.0, delta=3.0)
        self.assertNotIn("SNAPPED", r)

    def test_automatic_watersheds(self):
        r = run("automaticwatersheds", DEM=DEM, MIN_AREA_KM2=100, BASINS=TMP)
        areas = [f["aire_km2"] for f in r["BASINS"].getFeatures()]
        self.assertGreater(len(areas), 1)
        self.assertGreaterEqual(min(areas), 100)

    def test_subbasins_cover_the_basin(self):
        for method in range(4):
            r = run("subbasins", DEM=DEM, OUTLET=OUTLET, RADIUS=300, METHOD=method, MIN_AREA_KM2=80, MIN_ORDER=3,
                    SPLIT_KM2=60, SUBBASINS=TMP, BASIN=TMP)
            total = sum(f["aire_km2"] for f in r["SUBBASINS"].getFeatures())
            self.assertAlmostEqual(total, next(r["BASIN"].getFeatures())["aire_km2"], delta=0.01)
            self.assertGreater(r["SUBBASINS"].featureCount(), 2, method)

    def test_stream_network(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            r = run("streamnetwork", DEM=DEM, THRESHOLD_KM2=5, STREAMS=os.path.join(d, "s.gpkg"),
                    FILLED=os.path.join(d, "f.tif"), DIRECTIONS=TMP, ACCUMULATION=os.path.join(d, "a.img"))
            streams = QgsVectorLayer(r["STREAMS"], "s", "ogr")
            self.assertGreaterEqual(max(f["strahler"] for f in streams.getFeatures()), 4)
            self.assertGreaterEqual(min(f["aire_amont_km2"] for f in streams.getFeatures()), 5 - 0.01)
            for k in ("FILLED", "DIRECTIONS", "ACCUMULATION"):
                self.assertTrue(QgsRasterLayer(r[k], k).isValid(), k)
            raw = run("streamnetwork", DEM=DEM, FILL=2, STREAMS=TMP, FILLED=os.path.join(d, "raw.tif"))
            self.assertTrue(QgsRasterLayer(raw["FILLED"], "raw").isValid())
            del streams

    def test_every_index_curvature_and_landform(self):
        size = QgsRasterLayer(DEM, "d")
        for name, key, n in (("terrainindex", "INDEX", 9), ("curvature", "TYPE", 7), ("landforms", "METHOD", 6)):
            for i in range(n):
                r = run(name, DEM=DEM, OUTPUT=TMP, **{key: i})
                out = QgsRasterLayer(r["OUTPUT"], "o")
                self.assertTrue(out.isValid(), (name, i))
                self.assertEqual((out.width(), out.height()), (size.width(), size.height()))
                self.assertEqual(out.extent().toString(1), size.extent().toString(1))
                s = out.dataProvider().bandStatistics(1)
                self.assertGreater(s.maximumValue, s.minimumValue, (name, i))

    def test_batch_gives_the_same_result_twice(self):
        a, b = (run("terrainindex", DEM=DEM, INDEX=0, SIZE=500, OUTPUT=TMP)["OUTPUT"] for _ in range(2))
        self.assertNotEqual(a, b)
        layers = [QgsRasterLayer(x, "x") for x in (a, b)]
        sa, sb = (lyr.dataProvider().bandStatistics(1) for lyr in layers)
        self.assertEqual((sa.minimumValue, sa.maximumValue), (sb.minimumValue, sb.maximumValue))

    def stats(self, path):
        lyr = QgsRasterLayer(path, "x")
        s = lyr.dataProvider().bandStatistics(1)
        return round(s.minimumValue, 6), round(s.maximumValue, 6)

    def test_default_window_is_the_one_of_the_panel(self):
        """Sans taille : fenêtres du panneau (VRM 90 m, position relative 1 000 m), pas une valeur commune."""
        for index, size in ((0, 300), (2, 90), (3, 1000)):
            a = run("terrainindex", DEM=DEM, INDEX=index, OUTPUT=TMP)["OUTPUT"]
            b = run("terrainindex", DEM=DEM, INDEX=index, SIZE=size, OUTPUT=TMP)["OUTPUT"]
            self.assertEqual(self.stats(a), self.stats(b), index)

    def test_raster_outputs_on_disk(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            out = os.path.join(d, "o.tif")
            run("terrainindex", DEM=DEM, INDEX=1, OUTPUT=out)
            first = self.stats(out)
            gdal.Info(out, stats=True)          # crée o.tif.aux.xml
            run("curvature", DEM=DEM, OUTPUT=out)
            self.assertNotEqual(self.stats(out), first)
            with self.assertRaises(QgsProcessingException):
                run("curvature", DEM=DEM, OUTPUT=os.path.join(d, "o.vrt"))

    def test_dem_inside_an_archive(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            z = os.path.join(d, "dem.zip")
            with zipfile.ZipFile(z, "w") as f:
                f.write(DEM, "dem.tif")
            r = run("curvature", DEM="/vsizip/{}/dem.tif".format(z.replace("\\", "/")), OUTPUT=TMP)
            self.assertTrue(QgsRasterLayer(r["OUTPUT"], "o").isValid())

    def test_style_applied_when_loaded(self):
        ctx = QgsProcessingContext()
        ctx.setProject(QgsProject.instance())
        fb = QgsProcessingFeedback()
        r = processing.runAndLoadResults("tgs:landforms", {"DEM": DEM, "METHOD": 0, "OUTPUT": TMP}, feedback=fb,
                                         context=ctx)
        self.assertTrue(r["OUTPUT"])
        lyr = list(QgsProject.instance().mapLayers().values())[-1]
        self.assertEqual(lyr.renderer().type(), "paletted")
        self.assertEqual(len(lyr.renderer().classes()), 10)
        QgsProject.instance().clear()

    def test_clear_errors(self):
        with self.assertRaises(QgsProcessingException) as e:
            run("watershedsfromoutlets", DEM=DEM, OUTLETS=self.points([(0, 0)]), BASINS=TMP)
        self.assertIn("MNT" if LANG == "fr" else "DEM", str(e.exception))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            geo = os.path.join(d, "geo.tif")
            processing.run("gdal:warpreproject", {"INPUT": DEM, "TARGET_CRS": "EPSG:4326", "OUTPUT": geo})
            with self.assertRaises(QgsProcessingException):
                run("curvature", DEM=geo, OUTPUT=TMP)

    def test_works_inside_a_model(self):
        """MNT → MNT corrigé (streamnetwork) → indice TPI (terrainindex)."""
        m = QgsProcessingModelAlgorithm("m", "g")
        m.addModelParameter(QgsProcessingParameterRasterLayer("dem", "dem"), QgsProcessingModelParameter("dem"))
        src = QgsProcessingModelChildParameterSource
        a = QgsProcessingModelChildAlgorithm("tgs:streamnetwork")
        a.setChildId("net")
        a.addParameterSources("DEM", [src.fromModelParameter("dem")])
        a.addParameterSources("FILLED", [src.fromStaticValue(TMP)])
        b = QgsProcessingModelChildAlgorithm("tgs:terrainindex")
        b.setChildId("idx")
        b.addParameterSources("DEM", [src.fromChildOutput("net", "FILLED")])
        b.addParameterSources("INDEX", [src.fromStaticValue(0)])
        out = QgsProcessingModelOutput("tpi")
        out.setChildId("idx")
        out.setChildOutputName("OUTPUT")
        b.setModelOutputs({"tpi": out})
        for c in (a, b):
            m.addChildAlgorithm(c)
        r = processing.run(m, {"dem": DEM, "idx:tpi": TMP})
        self.assertTrue(QgsRasterLayer(r["idx:tpi"], "t").isValid())


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=1).result
    plugin.unload()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if result.wasSuccessful() else 1)
