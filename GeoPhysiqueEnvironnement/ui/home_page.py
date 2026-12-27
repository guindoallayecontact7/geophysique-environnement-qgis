# -*- coding: utf-8 -*-
"""Page d'accueil : bassin versant en un clic, démonstration hors ligne et choix de la langue."""
import datetime
import os
import shutil

from qgis.PyQt.QtCore import Qt, QSettings, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer,
    QgsRectangle,
)

from ..analyses.watershed import SNAP_M, run_one_click
from ..engines.watershed_report import write_report
from ..i18n import _t, SETTING as LANGUAGE_SETTING
from .layers import ROOT_GROUP, add_result_layers, _group
from .pages import Page
from .widgets import Form, check, combo, note, spin

PLUGIN_DIR = os.path.dirname(os.path.dirname(__file__))
DEMO_DEM = os.path.join(PLUGIN_DIR, "demo", "wegnia_copernicus_90m.tif")
DEMO_OUTLET = (593325.0, 1470885.0)     # UTM 29N, exutoire du bassin de Wegnia (Mali)
WGS84 = "EPSG:4326"
REPORT_MAPS = ("bassin", "hypsometrie", "sous_bassins")
VISIBLE = {"bassin", "sous_bassins", "reseau", "ombrage", "exutoires"}


class HomePage(Page):
    key, caption = "home", _t("Accueil")

    def build(self):
        self.last = None        # dernier résultat « un clic »
        logo = QPixmap(os.path.join(PLUGIN_DIR, "icons", "terra_geo_science_logo.png"))
        if not logo.isNull():
            lab = QLabel()
            lab.setPixmap(logo.scaledToWidth(300, Qt.TransformationMode.SmoothTransformation))
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lay.addWidget(lab)
        intro = QLabel(_t("<b>Cliquez sur une rivière, obtenez son bassin versant.</b><br/>TGS télécharge le MNT, "
                          "délimite le bassin et ses sous-bassins, calcule 30 paramètres et écrit un rapport PDF."))
        intro.setWordWrap(True)
        self.lay.addWidget(intro)
        self.run_button(_t("CLIQUER UNE RIVIÈRE SUR LA CARTE"), self.pick)
        b = QPushButton(_t("Essayer avec l'exemple de Wegnia (Mali), sans Internet"))
        b.clicked.connect(self.demo)
        self.dock.run_buttons.append(b)
        self.lay.addWidget(b)

        f = Form(_t("Options"))
        self.dem_mode = combo([(_t("Télécharger le MNT (Copernicus 30 m, sans compte)"), "download"),
                               (_t("Utiliser mon MNT actif"), "active")],
                              _t("Le téléchargement prend toutes les dalles nécessaires au bassin entier"))
        f.row(_t("Relief"), self.dem_mode)
        self.radius = spin(SNAP_M, 30, 5000, 50, 0, " m",
                           _t("L'exutoire est placé sur le cours d'eau le plus important dans ce rayon"))
        f.row(_t("Chercher la rivière à moins de"), self.radius)
        self.want_sub = f.full(check(_t("Découper aussi en sous-bassins"), True))
        self.want_pdf = f.full(check(_t("Écrire le rapport PDF avec les cartes"), True))
        self.lay.addWidget(f)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setStyleSheet("background:#e6f0ea;color:#0b4a2c;padding:8px;")
        self.summary.hide()
        self.lay.addWidget(self.summary)
        h = QHBoxLayout()
        self.open_pdf = QPushButton(_t("Ouvrir le rapport"))
        self.open_pdf.clicked.connect(self._open_report)
        self.bigger_btn = QPushButton(_t("Prendre la rivière plus grosse"))
        self.bigger_btn.clicked.connect(self._use_bigger)
        for w in (self.open_pdf, self.bigger_btn):
            w.setVisible(False)
            h.addWidget(w)
        self.lay.addLayout(h)

        g = Form(_t("Langue"))
        self.language = combo([(_t("Automatique (langue de QGIS)"), "auto"), ("Français", "fr"), ("English", "en")])
        i = self.language.findData(str(QSettings().value(LANGUAGE_SETTING, "auto") or "auto"))
        self.language.setCurrentIndex(max(0, i))
        self.language.currentIndexChanged.connect(self._save_language)
        g.row("Language / Langue", self.language)
        self.lay.addWidget(g)
        self.lay.addWidget(note(_t("Pour aller plus loin, les rubriques à gauche donnent accès à toutes les analyses : "
                                   "relief, géomorphologie, hydrologie, profils, cartes et images satellites.")))

    # ------------------------------------------------------------------ lancement
    def pick(self):
        if self.dem_mode.currentData() == "active" and self.dock.dem_params() is None:
            return
        self.dock.pick_point(self._picked)
        self.dock.log(_t("Zoomez sur la rivière puis cliquez dessus."))

    def _picked(self, pt):
        crs = self.dock.iface.mapCanvas().mapSettings().destinationCrs()
        self.start(pt, crs)

    def start(self, pt, crs):
        """Lance la chaîne depuis un point (QgsPointXY) dans le SCR donné."""
        params = {"snap_radius_m": self.radius.value(), "subbasins": self.want_sub.isChecked()}
        prj = QgsProject.instance()
        if self.dem_mode.currentData() == "active":
            dem = self.dock.dem_params()
            if dem is None:
                return
            p = QgsCoordinateTransform(crs, self.dock.dem_layer().crs(), prj).transform(QgsPointXY(pt))
            params.update(dem, x=p.x(), y=p.y())
        else:
            p = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem(WGS84), prj).transform(QgsPointXY(pt))
            params.update(lon=p.x(), lat=p.y())
        self.dock.run_raw(_t("Bassin versant en un clic"), run_one_click, params, self._done)

    def demo(self):
        """Exemple embarqué : aucun réseau, résultat en quelques secondes."""
        if self.dock.task is not None:
            self.dock.warn(_t("Un traitement est déjà en cours."))
            return
        folder = os.path.join(self.dock.ctx.workspace, "demo")
        path = os.path.join(folder, os.path.basename(DEMO_DEM))
        try:
            os.makedirs(folder, exist_ok=True)
            if not os.path.exists(path):
                shutil.copy2(DEMO_DEM, path)
        except OSError as exc:
            self.dock.warn(_t("Impossible de préparer l'exemple : {}").format(exc))
            return
        self.dock.run_raw(_t("Exemple de Wegnia"), run_one_click,
                          {"dem_path": path, "x": DEMO_OUTLET[0], "y": DEMO_OUTLET[1],
                           "snap_radius_m": SNAP_M, "subbasins": self.want_sub.isChecked()}, self._done)

    # ------------------------------------------------------------------ résultat
    def _done(self, res):
        dock, prj = self.dock, QgsProject.instance()
        self.last = res
        self._activate_dem(res["dem"])
        for r in res["results"]:
            added = add_result_layers(r)
            for spec in r.layers:
                node = prj.layerTreeRoot().findLayer(added[id(spec)].id()) if id(spec) in added else None
                if node is not None:
                    node.setItemVisibilityChecked(spec.map_key in VISIBLE)
            for w in r.warnings:
                dock.log("⚠ " + w)
        basin = next(r for r in res["results"] if r.module == "bassins")
        # le bassin en dernier : ses cartes prennent son réseau, pas celui des sous-bassins
        for r in sorted(res["results"], key=lambda r: r is basin):
            dock.registry.add(r)
        self._zoom(basin)
        res["pdf"] = None
        if self.want_pdf.isChecked():
            try:
                res["pdf"] = self._report(res, basin)
            except Exception as exc:  # noqa: BLE001 - le bassin reste utilisable sans le rapport
                QApplication.restoreOverrideCursor()
                dock.log("✘ " + _t("Rapport PDF non écrit : {}").format(exc))
        self._show_summary(res)
        dock.iface.messageBar().pushSuccess("TGS", _t("Bassin versant délimité : {:,.1f} km².").format(
            res["row"]["aire_km2"]).replace(",", " "))

    def _activate_dem(self, path):
        prj = QgsProject.instance()
        for lyr in prj.mapLayers().values():
            if isinstance(lyr, QgsRasterLayer) and os.path.normcase(os.path.normpath(
                    lyr.source().split("|")[0])) == os.path.normcase(os.path.normpath(path)):
                self.dock.dem.setLayer(lyr)
                return
        lyr = QgsRasterLayer(path, _t("MNT du bassin"), "gdal")
        if lyr.isValid():
            prj.addMapLayer(lyr, False)
            node = _group(prj.layerTreeRoot(), ROOT_GROUP).addLayer(lyr)
            node.setItemVisibilityChecked(False)
            self.dock.dem.setLayer(lyr)

    def _zoom(self, basin):
        from .layers import project_layer
        spec = next((s for s in basin.layers if s.map_key == "bassin"), None)
        lyr = project_layer(spec) if spec else None
        if lyr is None:
            return
        canvas = self.dock.iface.mapCanvas()
        g = QgsGeometry.fromRect(QgsRectangle(lyr.extent()))
        g.transform(QgsCoordinateTransform(lyr.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance()))
        box = g.boundingBox()
        canvas.setExtent(box.buffered(0.08 * max(box.width(), box.height())))
        canvas.refresh()

    def _report(self, res, basin):
        dock = self.dock
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = os.path.join(dock.ctx.workspace, "10_Rapports", "bassin_" + stamp)
        dock.log(_t("Cartes et rapport PDF en cours d'écriture…"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            specs = [s for s in (dock.map_builder.spec_for_key(k) for k in REPORT_MAPS
                                 if k != "sous_bassins" or len(res["results"]) > 2) if s is not None]
            maps = dock.map_builder.export(specs, folder, "png", dpi=130)
            sub = next((r for r in res["results"] if r.module == "sous_bassins"), None)
            path = write_report(basin, res["row"], maps, os.path.join(folder, _t("rapport_bassin_versant") + ".pdf"),
                                self._sub_rows(sub))
        finally:
            QApplication.restoreOverrideCursor()
        dock.map_files += maps
        dock.log("✔ " + _t("Rapport : {}").format(path))
        return path

    @staticmethod
    def _sub_rows(sub):
        return sub.extra.get("rows") if sub is not None else None

    def _show_summary(self, res):
        r = res["row"]
        lines = [_t("<b>Bassin de {:,.1f} km²</b> - altitudes {:.0f} à {:.0f} m - pente moyenne {:.1f}° - "
                    "cours d'eau principal {:.1f} km").format(
                        r["aire_km2"], r["z_min"], r["z_max"], r["pente_moy"], r["lcp_km"]).replace(",", " ")]
        if not res["complete"]:
            lines.append(_t("⚠ Le bassin touche le bord du MNT : il est probablement incomplet."))
        if res["bigger"]:
            lines.append(_t("⚠ Une rivière plus grosse ({:,.0f} km²) passe à {:.0f} m du point retenu.").format(
                res["bigger"]["area_km2"], res["bigger"]["distance_m"]).replace(",", " "))
        self.summary.setText("<br/>".join(lines))
        self.summary.show()
        self.open_pdf.setVisible(bool(res.get("pdf")))
        self.bigger_btn.setVisible(bool(res["bigger"]))

    def _open_report(self):
        if self.last and self.last.get("pdf"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last["pdf"]))

    def _use_bigger(self):
        big = self.last and self.last.get("bigger")
        if big:
            self.start(QgsPointXY(big["x"], big["y"]), QgsCoordinateReferenceSystem.fromWkt(self.last["crs_wkt"]))

    def _save_language(self):
        QSettings().setValue(LANGUAGE_SETTING, self.language.currentData())
        self.dock.iface.messageBar().pushInfo("TGS", "La langue changera au prochain démarrage de QGIS. / "
                                                     "The language will change the next time QGIS starts.")
