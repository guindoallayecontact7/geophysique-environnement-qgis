# -*- coding: utf-8 -*-
"""Outils TGS de la boîte Traitements : utilisables en lot, dans un modèle et avec qgis_process.

Chaque outil appelle le même moteur que le panneau (paquet `analyses`), dans un
dossier temporaire, puis copie les couches demandées vers les sorties choisies.
Les noms d'outils et de paramètres sont en anglais et ne changent pas avec la langue.
"""
import os
import shutil
import tempfile
from collections import deque

from osgeo import gdal
from qgis.core import (
    Qgis, QgsFeature, QgsFeatureRequest, QgsFeatureSink, QgsFields, QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface, QgsProcessingOutputNumber, QgsProcessingParameterBand,
    QgsProcessingParameterBoolean, QgsProcessingParameterDefinition, QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource, QgsProcessingParameterNumber,
    QgsProcessingParameterPoint, QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
    QgsProcessingUtils, QgsRasterFileWriter, QgsVectorLayer, QgsCoordinateReferenceSystem,
)

from ..analyses import basins, geomorphology, hydrology, morphometry_indices, watershed
from ..analyses.common import Context, km2_to_cells
from ..core.geomorph import CURVATURE_NAMES
from ..core.grid import Canceled, Feedback
from ..engines.styles import apply_style
from ..i18n import _t

FILLS = ("fill", "fill_depth", "none")
FLOWS = ("d8", "mfd", "dinf")
INDICES = ("tpi", "tri", "vrm", "rsp", "twi", "spi", "ls", "hi", "dissection")
WINDOW_OF = {"tpi": "tpi_radius_m", "vrm": "vrm_window_m", "rsp": "rsp_window_m", "hi": "hi_window_m",
             "dissection": "dissection_window_m"}
LANDFORMS = (("weiss", "unites"), ("wood", "elements_wood"), ("position", "position_versant"),
             ("slope_forms", "formes_versants"), ("forms", "formes"), ("ridges", "cretes"))
SUB_METHODS = ("superficie", "strahler", "liens", "seuil")


# --------------------------------------------------------------------------- compatibilité des énumérations
def _source_type(name):
    """Type de couche : Qgis.ProcessingSourceType (QGIS ≥ 3.36) ou QgsProcessing.SourceType."""
    new = getattr(Qgis, "ProcessingSourceType", None)
    return getattr(new, name) if new is not None else getattr(QgsProcessing.SourceType, "Type" + name)


def _number_type(name):
    new = getattr(Qgis, "ProcessingNumberParameterType", None)
    return getattr(new, name) if new is not None else getattr(QgsProcessingParameterNumber.Type, name)


def _wkb(name):
    new = getattr(Qgis, "WkbType", None)
    if new is not None:
        return getattr(new, name)
    from qgis.core import QgsWkbTypes
    return getattr(QgsWkbTypes, name)


def _advanced(param):
    param.setFlags(param.flags() | QgsProcessingParameterDefinition.Flag.FlagAdvanced)
    return param


def _number(name, label, default, minimum=0.0, maximum=1e12, integer=False, advanced=False):
    p = QgsProcessingParameterNumber(name, label, _number_type("Integer" if integer else "Double"), default,
                                     False, minimum, maximum)
    return _advanced(p) if advanced else p


class _Styler(QgsProcessingLayerPostProcessorInterface):
    """Applique le style TGS à la couche chargée dans le projet (fil principal).

    QGIS charge les couches après la destruction de l'outil et ne garde pas de
    référence Python : `alive` retient les derniers styles jusque-là.
    """

    alive = deque(maxlen=500)

    def __init__(self, style):
        super().__init__()
        self.style = style

    def postProcessLayer(self, layer, context, feedback):
        apply_style(layer, self.style)


# --------------------------------------------------------------------------- base commune
class TgsAlgorithm(QgsProcessingAlgorithm):
    NAME = TITLE = GROUP = GROUP_ID = HELP = ""

    def createInstance(self):
        return type(self)()

    def name(self):
        return self.NAME

    def displayName(self):
        return self.TITLE

    def group(self):
        return self.GROUP

    def groupId(self):
        return self.GROUP_ID

    def shortHelpString(self):
        return self.HELP

    def helpUrl(self):
        return "https://github.com/guindoallayecontact7/geophysique-environnement-qgis"

    # ---- paramètres partagés
    def add_dem(self):
        self.addParameter(QgsProcessingParameterRasterLayer("DEM", _t("MNT (SCR projeté en mètres)")))
        self.addParameter(_advanced(QgsProcessingParameterBand("BAND", _t("Bande du MNT"), 1, "DEM")))

    def add_routing(self, threshold=True):
        self.addParameter(_advanced(QgsProcessingParameterEnum(
            "FILL", _t("Correction des dépressions"), [hydrology.FILL_LABELS[k] for k in FILLS], False, 0)))
        self.addParameter(_number("MAX_DEPTH", _t("Profondeur maximale comblée (m), si limitée en profondeur"), 2.0,
                                  advanced=True))
        if threshold:
            self.addParameter(_number("THRESHOLD_KM2", _t("Aire drainée minimale d'un cours d'eau (km², 0 = automatique)"),
                                      0.0))

    def add_sink(self, name, label, kind, optional=False, default=True):
        p = QgsProcessingParameterFeatureSink(name, label, _source_type(kind), None, optional, default)
        self.addParameter(p)

    def add_raster(self, name, label, optional=False, default=True):
        self.addParameter(QgsProcessingParameterRasterDestination(name, label, None, optional, default))

    # ---- exécution
    def dem_params(self, parameters, context, ctx):
        lyr = self.parameterAsRasterLayer(parameters, "DEM", context)
        if lyr is None or not lyr.isValid():
            raise QgsProcessingException(self.invalidRasterError(parameters, "DEM"))
        if lyr.providerType() != "gdal":
            raise QgsProcessingException(_t("Le MNT doit être un fichier raster local (fournisseur GDAL)."))
        band = self.parameterAsInt(parameters, "BAND", context)
        path = lyr.source().split("|")[0]
        if not os.path.isfile(path):        # table de GeoPackage, NetCDF, /vsizip/... : copie en GeoTIFF
            path = os.path.join(ctx.workspace, "input_dem.tif")
            if gdal.Translate(path, lyr.source(), bandList=[band]) is None:
                raise QgsProcessingException(_t("Impossible d'ouvrir le raster : {}").format(lyr.source()))
            band = 1
        return lyr, {"dem_path": path, "band": band}

    def routing(self, parameters, context, ctx, p):
        p["fill"] = FILLS[self.parameterAsEnum(parameters, "FILL", context)]
        p["max_depth"] = self.parameterAsDouble(parameters, "MAX_DEPTH", context)
        km2 = self.parameterAsDouble(parameters, "THRESHOLD_KM2", context) if "THRESHOLD_KM2" in parameters else 0.0
        if km2 > 0:
            p["threshold_cells"] = max(2.0, km2_to_cells(km2, ctx.grid(p["dem_path"], p["band"])))
        return p

    def processAlgorithm(self, parameters, context, feedback):
        base = tempfile.mkdtemp(prefix="tgs_", dir=QgsProcessingUtils.tempFolder())
        fb = Feedback(feedback.setProgress, feedback.pushInfo, feedback.isCanceled)
        try:
            return self.compute(parameters, context, feedback, Context(base), fb)
        except Canceled:
            raise QgsProcessingException(_t("Traitement annulé par l'utilisateur."))
        except MemoryError:
            raise QgsProcessingException(_t("Mémoire insuffisante pour ce MNT : découpez la zone ou rééchantillonnez-le."))
        except (ValueError, RuntimeError, OSError) as exc:
            raise QgsProcessingException(str(exc))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def compute(self, parameters, context, feedback, ctx, fb):
        raise NotImplementedError

    # ---- sorties
    def warn(self, result, feedback):
        for w in result.warnings:
            feedback.pushWarning(w)

    def _style_on_load(self, dest, style, context):
        if style and context.willLoadLayerOnCompletion(dest):
            styler = _Styler(style)
            _Styler.alive.append(styler)
            context.layerToLoadOnCompletionDetails(dest).setPostProcessor(styler)

    def vector_out(self, parameters, name, result, table, context):
        """Copie la table `table` du GeoPackage du moteur vers la sortie `name`. Renvoie son identifiant."""
        spec = next((s for s in result.layers if s.kind == "vector" and s.layer == table), None)
        src = QgsVectorLayer(spec.uri, table, "ogr") if spec is not None else None
        if src is None or not src.isValid():
            return None
        idx = [i for i, f in enumerate(src.fields()) if f.name().lower() != "fid"]
        fields = QgsFields()
        for i in idx:
            fields.append(src.fields()[i])
        sink, dest = self.parameterAsSink(parameters, name, context, fields, src.wkbType(), src.crs())
        if sink is None:
            return None
        for f in src.getFeatures():
            new = QgsFeature(fields)
            new.setGeometry(f.geometry())
            new.setAttributes([f[i] for i in idx])
            if not sink.addFeature(new, QgsFeatureSink.Flag.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(sink, parameters, name))
        del sink, src
        self._style_on_load(dest, spec.style, context)
        return dest

    def raster_out(self, parameters, name, path, style, context):
        dest = self.parameterAsOutputLayer(parameters, name, context)
        if not dest:
            return None
        driver = QgsRasterFileWriter.driverForExtension(os.path.splitext(dest)[1]) or "GTiff"
        if driver == "VRT":     # un VRT pointerait vers le fichier temporaire, effacé à la fin
            raise QgsProcessingException(_t("Le format VRT ne convient pas à cette sortie : choisissez un GeoTIFF (.tif)."))
        for old in (dest + ".aux.xml", dest + ".ovr"):      # statistiques et aperçus de l'ancien fichier
            if os.path.exists(old):
                os.remove(old)
        if driver == "GTiff":
            shutil.copyfile(path, dest)
        elif gdal.Translate(dest, path, format=driver) is None:
            raise QgsProcessingException(_t("Écriture impossible : {}").format(dest))
        self._style_on_load(dest, style, context)
        return dest

    def layer_out(self, parameters, name, result, map_key, context):
        spec = next((s for s in result.layers if s.kind == "raster" and s.map_key == map_key), None)
        return self.raster_out(parameters, name, spec.path, spec.style, context) if spec is not None else None


def _clean(outputs):
    return {k: v for k, v in outputs.items() if v is not None}


BASINS, BASINS_ID = _t("Bassins versants"), "watersheds"
HYDRO, HYDRO_ID = _t("Hydrologie"), "hydrology"
RELIEF, RELIEF_ID = _t("Relief et formes du terrain"), "terrain"
FIELDS_NOTE = _t("Chaque polygone porte environ 30 paramètres morphométriques : aire_km2, perim_km, kc_gravelius, "
                 "pente_moy (degrés), dens_drain, strahler_max, lcp_km, tc_kirpich_min, tc_giandotti_h... "
                 "touche_bord = 1 signale un bassin probablement incomplet.")


# --------------------------------------------------------------------------- bassins
class OneClickWatershed(TgsAlgorithm):
    NAME = "oneclickwatershed"
    TITLE = _t("Bassin en un clic (MNT téléchargé)")
    GROUP, GROUP_ID = BASINS, BASINS_ID
    HELP = _t("Délimite le bassin versant d'un point, partout dans le monde. Le MNT Copernicus 30 m est téléchargé sans "
              "compte, et la zone s'agrandit jusqu'à contenir tout le bassin. Demande une connexion Internet.") + \
        "\n\n" + FIELDS_NOTE

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterPoint("POINT", _t("Point sur la rivière")))
        self.addParameter(_number("RADIUS", _t("Chercher la rivière à moins de (m)"), watershed.SNAP_M, 0.0, 20000.0))
        self.add_sink("BASIN", _t("Bassin versant"), "VectorPolygon")
        self.add_sink("SUBBASINS", _t("Sous-bassins versants"), "VectorPolygon", True)
        self.add_sink("STREAMS", _t("Réseau hydrographique"), "VectorLine", True)
        self.add_raster("DEM", _t("MNT du bassin"), True, False)
        self.addOutput(QgsProcessingOutputNumber("AREA_KM2", _t("Superficie (km²)")))

    def compute(self, parameters, context, feedback, ctx, fb):
        pt = self.parameterAsPoint(parameters, "POINT", context, QgsCoordinateReferenceSystem("EPSG:4326"))
        want_sub = bool(parameters.get("SUBBASINS"))
        res = watershed.run_one_click(
            {"lon": pt.x(), "lat": pt.y(), "snap_radius_m": self.parameterAsDouble(parameters, "RADIUS", context),
             "subbasins": want_sub,
             # gardé jusqu'à la fermeture de QGIS : un second essai ne retélécharge pas
             "dem_folder": os.path.join(QgsProcessingUtils.tempFolder(), "tgs_dem")}, ctx, fb)
        basin = next(r for r in res["results"] if r.module == "bassins")
        sub = next((r for r in res["results"] if r.module == "sous_bassins"), None)
        self.warn(basin, feedback)
        if want_sub and sub is None:    # la sortie demandée doit exister, même pour un très petit bassin
            feedback.pushWarning(_t("Bassin trop petit pour être découpé : la couche des sous-bassins contient le bassin entier."))
        return _clean({
            "BASIN": self.vector_out(parameters, "BASIN", basin, "bassins_versants", context),
            "SUBBASINS": (self.vector_out(parameters, "SUBBASINS", sub, "sous_bassins", context) if sub is not None
                          else self.vector_out(parameters, "SUBBASINS", basin, "bassins_versants", context)),
            "STREAMS": self.vector_out(parameters, "STREAMS", basin, "reseau", context),
            "DEM": self.raster_out(parameters, "DEM", res["dem"], None, context),
            "AREA_KM2": res["row"]["aire_km2"]})


class WatershedsFromOutlets(TgsAlgorithm):
    NAME = "watershedsfromoutlets"
    TITLE = _t("Bassins depuis des exutoires")
    GROUP, GROUP_ID = BASINS, BASINS_ID
    HELP = _t("Délimite un bassin par point de la couche d'exutoires. Chaque point est recalé sur le cours d'eau le plus "
              "important dans le rayon indiqué (0 = aucun recalage). Si un exutoire est en amont d'un autre, son bassin "
              "est soustrait du bassin aval.") + "\n\n" + FIELDS_NOTE

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.addParameter(QgsProcessingParameterFeatureSource("OUTLETS", _t("Exutoires (points)"),
                                                              [_source_type("VectorPoint")]))
        self.addParameter(_number("RADIUS", _t("Rayon de recalage (m)"), 150.0, 0.0, 20000.0))
        self.add_routing()
        self.add_sink("BASINS", _t("Bassins versants"), "VectorPolygon")
        self.add_sink("STREAMS", _t("Réseau hydrographique"), "VectorLine", True)
        self.add_sink("SNAPPED", _t("Exutoires corrigés"), "VectorPoint", True, False)

    def compute(self, parameters, context, feedback, ctx, fb):
        dem, p = self.dem_params(parameters, context, ctx)
        source = self.parameterAsSource(parameters, "OUTLETS", context)
        if source is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, "OUTLETS"))
        request = QgsFeatureRequest().setDestinationCrs(dem.crs(), context.transformContext())
        pts = []
        for f in source.getFeatures(request):
            if f.hasGeometry():
                for v in f.geometry().vertices():
                    pts.append((v.x(), v.y(), _t("Exutoire {}").format(f.id())))
        if not pts:
            raise QgsProcessingException(_t("Aucun exutoire défini."))
        radius = self.parameterAsDouble(parameters, "RADIUS", context)
        p = self.routing(parameters, context, ctx, p)
        res = basins.run_outlets(dict(p, outlets=pts, snap=radius > 0, snap_radius_m=radius), ctx, fb)
        self.warn(res, feedback)
        return _clean({"BASINS": self.vector_out(parameters, "BASINS", res, "bassins_versants", context),
                       "STREAMS": self.vector_out(parameters, "STREAMS", res, "reseau", context),
                       "SNAPPED": self.vector_out(parameters, "SNAPPED", res, "exutoires_corriges", context)})


class AutomaticWatersheds(TgsAlgorithm):
    NAME = "automaticwatersheds"
    TITLE = _t("Bassins automatiques")
    GROUP, GROUP_ID = BASINS, BASINS_ID
    HELP = _t("Délimite tous les bassins du MNT dont la superficie dépasse le minimum choisi, sans exutoire à "
              "fournir.") + "\n\n" + FIELDS_NOTE

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.addParameter(_number("MIN_AREA_KM2", _t("Superficie minimale des bassins (km²)"), 5.0, 0.0001))
        self.addParameter(QgsProcessingParameterBoolean(
            "EXCLUDE_EDGE", _t("Exclure les bassins qui touchent le bord du MNT"), False))
        self.add_routing()
        self.add_sink("BASINS", _t("Bassins versants"), "VectorPolygon")
        self.add_sink("STREAMS", _t("Réseau hydrographique"), "VectorLine", True)
        self.add_sink("OUTLETS", _t("Exutoires détectés"), "VectorPoint", True, False)

    def compute(self, parameters, context, feedback, ctx, fb):
        _, p = self.dem_params(parameters, context, ctx)
        p = self.routing(parameters, context, ctx, p)
        p.update(min_area_km2=self.parameterAsDouble(parameters, "MIN_AREA_KM2", context),
                 exclude_edge=self.parameterAsBool(parameters, "EXCLUDE_EDGE", context))
        res = basins.run_auto(p, ctx, fb)
        self.warn(res, feedback)
        return _clean({"BASINS": self.vector_out(parameters, "BASINS", res, "bassins_versants", context),
                       "STREAMS": self.vector_out(parameters, "STREAMS", res, "reseau", context),
                       "OUTLETS": self.vector_out(parameters, "OUTLETS", res, "exutoires", context)})


class SubBasins(TgsAlgorithm):
    NAME = "subbasins"
    TITLE = _t("Sous-bassins d'un exutoire")
    GROUP, GROUP_ID = BASINS, BASINS_ID
    HELP = _t("Délimite le bassin d'un exutoire, puis le découpe en sous-bassins. Le champ « aval » donne le sous-bassin "
              "qui reçoit l'écoulement (0 = exutoire du bassin).") + "\n\n" + FIELDS_NOTE

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.addParameter(QgsProcessingParameterPoint("OUTLET", _t("Exutoire du bassin")))
        self.addParameter(_number("RADIUS", _t("Rayon de recalage (m)"), 150.0, 0.0, 20000.0))
        self.addParameter(QgsProcessingParameterEnum("METHOD", _t("Méthode de découpage"),
                                                     [basins.SUB_METHODS[k] for k in SUB_METHODS], False, 0))
        self.addParameter(_number("MIN_AREA_KM2", _t("Superficie minimale (km²), méthode par superficie"), 10.0, 0.0001))
        self.addParameter(_number("MIN_ORDER", _t("Ordre de Strahler minimal, méthode de Strahler"), 3, 1, 12, True))
        self.addParameter(_number("SPLIT_KM2", _t("Aire drainée (km²), méthode par seuil"), 10.0, 0.0001))
        self.add_routing()
        self.add_sink("SUBBASINS", _t("Sous-bassins versants"), "VectorPolygon")
        self.add_sink("BASIN", _t("Bassin versant"), "VectorPolygon", True, False)
        self.add_sink("STREAMS", _t("Réseau hydrographique"), "VectorLine", True)

    def compute(self, parameters, context, feedback, ctx, fb):
        dem, p = self.dem_params(parameters, context, ctx)
        pt = self.parameterAsPoint(parameters, "OUTLET", context, dem.crs())
        radius = self.parameterAsDouble(parameters, "RADIUS", context)
        p = self.routing(parameters, context, ctx, p)
        half = Feedback(lambda v: fb.progress(v * 0.6), fb.info, fb.is_canceled)
        basin = basins.run_outlets(dict(p, outlets=[(pt.x(), pt.y())], snap=radius > 0, snap_radius_m=radius), ctx, half)
        self.warn(basin, feedback)
        rest = Feedback(lambda v: fb.progress(60 + v * 0.4), fb.info, fb.is_canceled)
        res = basins.run_subbasins({
            "method": SUB_METHODS[self.parameterAsEnum(parameters, "METHOD", context)],
            "min_area_km2": self.parameterAsDouble(parameters, "MIN_AREA_KM2", context),
            "strahler_min": self.parameterAsInt(parameters, "MIN_ORDER", context),
            "threshold_km2": self.parameterAsDouble(parameters, "SPLIT_KM2", context)}, ctx, rest)
        self.warn(res, feedback)
        return _clean({"SUBBASINS": self.vector_out(parameters, "SUBBASINS", res, "sous_bassins", context),
                       "BASIN": self.vector_out(parameters, "BASIN", basin, "bassins_versants", context),
                       "STREAMS": self.vector_out(parameters, "STREAMS", res, "reseau", context)})


# --------------------------------------------------------------------------- hydrologie
class StreamNetwork(TgsAlgorithm):
    NAME = "streamnetwork"
    TITLE = _t("Réseau hydrographique et écoulements")
    GROUP, GROUP_ID = HYDRO, HYDRO_ID
    HELP = _t("Corrige les dépressions, calcule les directions D8 et extrait le réseau avec les ordres de Strahler et de "
              "Shreve. L'accumulation peut suivre D8, MFD ou D-Infinity ; le réseau suit toujours D8. Le réseau dépend "
              "de l'aire drainée minimale : comparez-le à une carte ou une image.")

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.add_routing()
        self.addParameter(QgsProcessingParameterEnum("FLOW", _t("Méthode d'accumulation"),
                                                     [hydrology.FLOW_LABELS[k] for k in FLOWS], False, 0))
        self.add_sink("STREAMS", _t("Réseau hydrographique"), "VectorLine")
        self.add_raster("FILLED", _t("MNT hydrologiquement corrigé"), True, False)
        self.add_raster("DIRECTIONS", _t("Directions d'écoulement (D8)"), True, False)
        self.add_raster("ACCUMULATION", _t("Accumulation des écoulements"), True, False)

    def compute(self, parameters, context, feedback, ctx, fb):
        _, p = self.dem_params(parameters, context, ctx)
        p = self.routing(parameters, context, ctx, p)
        p.update(flow=FLOWS[self.parameterAsEnum(parameters, "FLOW", context)],
                 products=["streams", "filled", "directions", "accumulation"])
        res = hydrology.run(p, ctx, fb)
        self.warn(res, feedback)
        filled = self.layer_out(parameters, "FILLED", res, "mnt_corrige", context)
        if filled is None and p["fill"] == "none":   # rien à corriger : la sortie demandée reste le MNT d'entrée
            filled = self._copy_input(parameters, p, ctx, context)
        return _clean({"STREAMS": self.vector_out(parameters, "STREAMS", res, "reseau", context), "FILLED": filled,
                       "DIRECTIONS": self.layer_out(parameters, "DIRECTIONS", res, "directions", context),
                       "ACCUMULATION": self.layer_out(parameters, "ACCUMULATION", res, "accumulation", context)})

    def _copy_input(self, parameters, p, ctx, context):
        from ..core.grid import write_raster
        g = ctx.grid(p["dem_path"], p["band"])
        path = write_raster(os.path.join(ctx.workspace, "dem.tif"), g.z, g)
        return self.raster_out(parameters, "FILLED", path, None, context)


# --------------------------------------------------------------------------- relief
class TerrainIndex(TgsAlgorithm):
    NAME = "terrainindex"
    TITLE = _t("Indice de terrain (TPI, TRI, VRM, TWI, SPI, LS...)")
    GROUP, GROUP_ID = RELIEF, RELIEF_ID
    HELP = _t("Calcule un indice par exécution. La taille en mètres est le rayon du TPI (300 m par défaut), ou la "
              "fenêtre du VRM (90 m), de la position relative, de l'intégrale hypsométrique et de la dissection (1 000 m) ; "
              "elle est ignorée pour les autres. TWI, SPI et LS suivent la méthode d'écoulement choisie, sur un MNT "
              "corrigé.")

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.addParameter(QgsProcessingParameterEnum(
            "INDEX", _t("Indice"), [morphometry_indices.LABELS[k][0] for k in INDICES], False, 0))
        self.addParameter(_number("SIZE", _t("Rayon ou fenêtre (m, 0 = valeur par défaut de l'indice)"), 0.0))
        self.addParameter(QgsProcessingParameterEnum("FLOW", _t("Méthode d'écoulement (TWI, SPI, LS)"),
                                                     [hydrology.FLOW_LABELS[k] for k in FLOWS], False, 1))
        self.add_routing(threshold=False)
        self.add_raster("OUTPUT", _t("Indice de terrain"))

    def compute(self, parameters, context, feedback, ctx, fb):
        _, p = self.dem_params(parameters, context, ctx)
        p = self.routing(parameters, context, ctx, p)
        key = INDICES[self.parameterAsEnum(parameters, "INDEX", context)]
        p.update(indices=[key], flow=FLOWS[self.parameterAsEnum(parameters, "FLOW", context)])
        size = self.parameterAsDouble(parameters, "SIZE", context)
        if key in WINDOW_OF and size > 0:
            p[WINDOW_OF[key]] = size
        res = morphometry_indices.run(p, ctx, fb)
        self.warn(res, feedback)
        spec = res.layers[0]
        return {"OUTPUT": self.raster_out(parameters, "OUTPUT", spec.path, spec.style, context)}


class Curvature(TgsAlgorithm):
    NAME = "curvature"
    TITLE = _t("Courbure")
    GROUP, GROUP_ID = RELIEF, RELIEF_ID
    HELP = _t("Courbure en 1/m, positive pour une forme convexe (Florinsky 2016, Wood 1996). L'échelle lisse le MNT avant "
              "le calcul : avec Copernicus ou SRTM, prenez au moins 3 cellules (0 = aucun lissage).")

    def initAlgorithm(self, config=None):
        self.add_dem()
        self.addParameter(QgsProcessingParameterEnum("TYPE", _t("Type de courbure"), list(CURVATURE_NAMES.values()),
                                                     False, 1))
        self.addParameter(_number("SCALE", _t("Échelle d'analyse (m)"), 90.0))
        self.add_raster("OUTPUT", _t("Courbure"))

    def compute(self, parameters, context, feedback, ctx, fb):
        _, p = self.dem_params(parameters, context, ctx)
        key = list(CURVATURE_NAMES)[self.parameterAsEnum(parameters, "TYPE", context)]
        p.update(curvatures=[key], products=[], scale_m=self.parameterAsDouble(parameters, "SCALE", context) or None)
        res = geomorphology.run(p, ctx, fb)
        self.warn(res, feedback)
        spec = res.layers[0]
        return {"OUTPUT": self.raster_out(parameters, "OUTPUT", spec.path, spec.style, context)}


class Landforms(TgsAlgorithm):
    NAME = "landforms"
    TITLE = _t("Formes du terrain (Weiss, Wood, Dikau)")
    GROUP, GROUP_ID = RELIEF, RELIEF_ID
    HELP = _t("Classe le terrain : 10 unités de Weiss (2001), éléments de Wood (1996), position sur le versant, formes de "
              "versant de Dikau (1989), concave / plane / convexe, crêtes et talwegs. La légende des classes est appliquée "
              "à la couche chargée. Ces classes aident à interpréter ; vérifiez-les sur le terrain.")

    def initAlgorithm(self, config=None):
        self.add_dem()
        labels = [_t("Unités géomorphologiques (Weiss 2001)"), _t("Éléments morphométriques (Wood 1996)"),
                  _t("Position sur le versant (Weiss 2001)"), _t("Formes de versant (profil × plan, Dikau 1989)"),
                  _t("Surfaces concaves, planes et convexes"), _t("Crêtes et talwegs")]
        self.addParameter(QgsProcessingParameterEnum("METHOD", _t("Classification"), labels, False, 0))
        self.addParameter(_number("SMALL_RADIUS", _t("Rayon TPI petite échelle (m)"), 300.0, 0.001))
        self.addParameter(_number("LARGE_RADIUS", _t("Rayon TPI grande échelle (m)"), 2000.0, 0.001))
        self.addParameter(_number("SCALE", _t("Échelle d'analyse des courbures (m)"), 90.0))
        self.add_raster("OUTPUT", _t("Formes du terrain"))

    def compute(self, parameters, context, feedback, ctx, fb):
        _, p = self.dem_params(parameters, context, ctx)
        product, map_key = LANDFORMS[self.parameterAsEnum(parameters, "METHOD", context)]
        p.update(curvatures=[], products=[product],
                 tpi_small_m=self.parameterAsDouble(parameters, "SMALL_RADIUS", context),
                 tpi_large_m=self.parameterAsDouble(parameters, "LARGE_RADIUS", context),
                 scale_m=self.parameterAsDouble(parameters, "SCALE", context) or None)
        res = geomorphology.run(p, ctx, fb)
        self.warn(res, feedback)
        return {"OUTPUT": self.layer_out(parameters, "OUTPUT", res, map_key, context)}


ALGORITHMS = (OneClickWatershed, WatershedsFromOutlets, AutomaticWatersheds, SubBasins, StreamNetwork, TerrainIndex,
              Curvature, Landforms)
