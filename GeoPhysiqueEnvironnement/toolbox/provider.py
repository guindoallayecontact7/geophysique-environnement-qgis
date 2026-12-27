# -*- coding: utf-8 -*-
"""Fournisseur « TGS » de la boîte à outils Traitements."""
import os

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .algorithms import ALGORITHMS

ICON = os.path.join(os.path.dirname(os.path.dirname(__file__)), "icons", "plugin.png")


class TgsProvider(QgsProcessingProvider):
    def id(self):
        return "tgs"

    def name(self):
        return "TGS - TerraGeo Science"

    def longName(self):
        return self.name()

    def icon(self):
        return QIcon(ICON)

    def loadAlgorithms(self):
        for cls in ALGORITHMS:
            self.addAlgorithm(cls())
