# -*- coding: utf-8 -*-
"""TGS - TerraGeo Science - cycle de vie de l'extension QGIS."""
import configparser
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMessageBox

from .i18n import _t

PLUGIN_DIR = os.path.dirname(__file__)
MENU = "&TGS - TerraGeo Science"


def plugin_version():
    """Read the version from metadata.txt so the About box never drifts."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(os.path.join(PLUGIN_DIR, "metadata.txt"), encoding="utf-8")
    return parser.get("general", "version", fallback="?")


class GeoPhysiquePlugin:
    """Ajoute le panneau TGS - TerraGeo Science (rubriques d'analyse)."""

    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.about_action = None
        self.dock = None
        self.provider = None

    def initProcessing(self):
        """Ajoute les outils TGS à la boîte Traitements (appelé aussi par qgis_process, sans interface)."""
        if self.provider is None:
            from qgis.core import QgsApplication
            from .toolbox.provider import TgsProvider
            self.provider = TgsProvider()
            QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        self.initProcessing()
        icon = QIcon(os.path.join(PLUGIN_DIR, "icons", "plugin.png"))
        self.action = QAction(icon, "TGS - TerraGeo Science", self.iface.mainWindow())
        self.action.setToolTip(_t("Analyses topographiques, morphométriques, géomorphologiques et hydrologiques"))
        self.action.triggered.connect(self.show_panel)
        self.about_action = QAction(_t("À propos de TGS - TerraGeo Science"), self.iface.mainWindow())
        self.about_action.triggered.connect(self.show_about)
        self.iface.addPluginToMenu(MENU, self.action)
        self.iface.addPluginToMenu(MENU, self.about_action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        if self.provider is not None:
            from qgis.core import QgsApplication
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.action:
            self.iface.removePluginMenu(MENU, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None
        if self.about_action:
            self.iface.removePluginMenu(MENU, self.about_action)
            self.about_action.deleteLater()
            self.about_action = None
        if self.dock:
            self.dock.cleanup()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

    def show_panel(self):
        if self.dock is None:
            from .ui.dock import MainDock
            self.dock = MainDock(self.iface, self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            from .ui.dock import PREFERRED_WIDTH
            try:
                self.iface.mainWindow().resizeDocks([self.dock], [PREFERRED_WIDTH], Qt.Orientation.Horizontal)
            except AttributeError:
                self.dock.resize(PREFERRED_WIDTH, self.dock.height())
        self.dock.show()
        self.dock.raise_()

    def show_about(self):
        QMessageBox.about(
            self.iface.mainWindow(),
            _t("À propos - TGS - TerraGeo Science"),
            _t("TGS - TerraGeo Science\n(Terrain • Hydrology • Geomorphology)\n"
            "Version {}\n"
            "Auteur : Allaye GUINDO\n\n").format(plugin_version()) +
            _t("Extension QGIS dédiée à la géographie physique et à l'environnement : analyses "
            "topographiques, morphométriques, géomorphologiques et hydrologiques, délimitation "
            "des bassins et sous-bassins versants, profils, cartographie et statistiques.\n\n"
            "Licence GPL-2.0 ou ultérieure.")
        )
